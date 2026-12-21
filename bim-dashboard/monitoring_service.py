"""Read-only Pipeline Monitor aggregation, anomaly detection, baseline, and cost intelligence."""
from __future__ import annotations

import json
import logging
import os
import re
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from cachetools import TTLCache
from google.cloud import bigquery

from monitoring_config import (
    BASELINE_LOOKBACK_WEEKS,
    BASELINE_MIN_MEDIAN_FOR_DROP,
    BASELINE_MIN_WEEKS,
    BASELINE_VOLUME_DROP_RATIO,
    BIGQUERY_BYTES_PER_TIB,
    BIGQUERY_ON_DEMAND_USD_PER_TIB,
    DEFAULT_GEMINI_MODEL,
    EXPECTED_SOURCES,
    GCP_BILLING_ACCOUNT_ID,
    GCP_BILLING_EXPORT_CONFIGURED,
    GCP_BILLING_STATUS_NOTE,
    GEMINI_PRICING_BY_MODEL,
    HIGH_REVIEW_MIN_PROCESSED,
    HIGH_REVIEW_RATE_RATIO,
    HIGH_UNRESOLVED_RATIO,
    INVALID_DATE_MIN_SAMPLES,
    INVALID_DATE_WARNING_RATIO,
    LEGACY_UNEXPECTED_METHODS,
    MISSING_SPONSOR_MIN_RECORDS,
    MISSING_SPONSOR_WARNING_RATIO,
    MONITOR_STAGE_DEFS,
    REVIEW_BACKLOG_WARNING_THRESHOLD,
    REVIEW_RATE_TARGET_HIGH_PCT,
    REVIEW_RATE_TARGET_LOW_PCT,
    REVIEW_REASON_LABELS,
    VERTEX_PRICING_VERSION,
    WEEKLY_COMPLETION_GRACE_MINUTES,
    ZERO_RECORD_BASELINE_MIN_MEDIAN,
)

logger = logging.getLogger(__name__)

SGT = timezone(timedelta(hours=8))
_MONITOR_CACHE: TTLCache = TTLCache(maxsize=24, ttl=60)
_LOG_CACHE: TTLCache = TTLCache(maxsize=64, ttl=60)

PROJECT_ID = os.getenv("GCP_PROJECT", "asiaone-generative-ai")
REGION = os.getenv("GCP_REGION", "asia-southeast1")
DATASET_ID = os.getenv("BQ_DATASET", "branded_content")

_SECRET_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"apify_api_[A-Za-z0-9_-]{8,}"), "[REDACTED_APIFY_TOKEN]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]{10,}", re.IGNORECASE), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"((?:token|api_key|apikey|secret|password)=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r'("(?:token|api_key|apikey|secret|password|authorization)"\s*:\s*")[^"]+(")', re.IGNORECASE), r"\1[REDACTED]\2"),
)


def _sanitize_log_text(text: Any) -> str:
    raw = str(text or "")
    for pat, repl in _SECRET_REDACT_PATTERNS:
        raw = pat.sub(repl, raw)
    return raw


def _safe_json(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _to_utc_dt(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    if isinstance(val, str) and val.strip():
        txt = val.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(txt)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except Exception:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
                try:
                    return datetime.strptime(val.strip(), fmt).replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
    return None


def fmt_sgt(val: Any) -> str | None:
    dt = _to_utc_dt(val)
    if dt is None:
        return None
    return dt.astimezone(SGT).strftime("%Y-%m-%d %H:%M SGT")


def fmt_sgt_date(val: Any) -> str | None:
    dt = _to_utc_dt(val)
    if dt is None:
        return None
    return dt.astimezone(SGT).strftime("%Y-%m-%d")


def _format_compact_window_sgt(
    window_start_utc: Any,
    window_end_utc: Any,
    execution_type: str | None = None,
) -> str | None:
    if execution_type == "huginn_backfill_recovery":
        return "Historical Backfill (2026)"
    ws = _to_utc_dt(window_start_utc)
    we = _to_utc_dt(window_end_utc)
    if not ws or not we:
        return None
    ws_sgt = ws.astimezone(SGT)
    we_sgt = we.astimezone(SGT)
    start_d = ws_sgt.date()
    end_d = (we_sgt - timedelta(seconds=1)).date() if (we_sgt.hour == 0 and we_sgt.minute == 0 and we_sgt.second == 0 and we_sgt > ws_sgt) else we_sgt.date()
    if end_d < start_d:
        end_d = start_d
    if start_d.year == end_d.year and start_d.month == end_d.month:
        return f"{start_d.day}–{end_d.day} {end_d.strftime('%b %Y')}"
    if start_d.year == end_d.year:
        return f"{start_d.day} {start_d.strftime('%b')}–{end_d.day} {end_d.strftime('%b %Y')}"
    return f"{start_d.day} {start_d.strftime('%b %Y')}–{end_d.day} {end_d.strftime('%b %Y')}"


def _format_execution_dropdown_label(run: dict[str, Any]) -> str:
    etype = run.get("execution_type") or "unknown"
    status = str(run.get("status") or "").upper()
    outcome = (
        "Recovered"
        if etype == "manual_backfill" and status == "SUCCESS"
        else ("Success" if status == "SUCCESS" else ("Partial" if status == "PARTIAL_FAILURE" else ("Running" if status == "RUNNING" else "Failed")))
    )
    if etype == "huginn_backfill_recovery":
        return f"Historical Huginn Recovery · {outcome}"
    if etype in ("scheduled", "manual_backfill"):
        win = _format_compact_window_sgt(run.get("window_start_utc"), run.get("window_end_utc"), etype)
        return f"{win} · Weekly Collection · {outcome}" if win else f"Weekly Collection · {outcome}"
    label = EXECUTION_TYPE_LABELS.get(etype, etype.replace("_", " ").title())
    dt_sgt = (run.get("started_at_sgt") or "")[:16]
    return f"{label} · {outcome}" + (f" ({dt_sgt})" if dt_sgt else "")


def _find_associated_classifier_run(
    target_run: dict[str, Any] | None,
    all_normalized: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Match a standalone manual_classifier run strictly to its triggering ingestion/Huginn run."""
    if not target_run or target_run.get("classifier"):
        return None
    if target_run.get("execution_type") not in ("scheduled", "manual_backfill", "huginn_backfill_recovery"):
        return None

    target_id = target_run.get("pipeline_run_id")
    target_wf = target_run.get("workflow_execution_id")
    t_start = _to_utc_dt(target_run.get("started_at"))
    t_end = _to_utc_dt(target_run.get("completed_at")) or t_start
    if t_start is None or t_end is None:
        return None

    # Find next chronological ingestion/recovery run after t_start so later batches never leak back
    later_ing_starts = [
        dt
        for r in all_normalized
        if r.get("pipeline_run_id") != target_id
        and r.get("execution_type") in ("scheduled", "manual_backfill", "huginn_backfill_recovery")
        and (dt := _to_utc_dt(r.get("started_at"))) is not None
        and dt > t_start
    ]
    next_ing_start = min(later_ing_starts) if later_ing_starts else None

    expected_new = int(
        ((target_run.get("huginn_discovery") or {}).get("added") if target_run.get("execution_type") == "huginn_backfill_recovery" else target_run.get("new_records"))
        or 0
    )

    clf_candidates = [
        r for r in all_normalized if r.get("execution_type") == "manual_classifier" and r.get("classifier")
    ]
    # 1. Explicit ID attribution takes precedence
    for c in clf_candidates:
        c_meta = c.get("ingestion_meta") or {}
        if target_wf and c.get("workflow_execution_id") == target_wf:
            return c
        if target_id and (c_meta.get("trigger_run_id") == target_id or c_meta.get("target_run_id") == target_id):
            return c

    # 2. Tight temporal + batch-size correlation (e.g. clf_35b2d9f82dc2 75s after Huginn recovery with 26 records)
    matches: list[tuple[float, dict[str, Any]]] = []
    for c in clf_candidates:
        c_start = _to_utc_dt(c.get("started_at"))
        if c_start is None or c_start <= t_start:
            continue
        if next_ing_start is not None and c_start >= next_ing_start:
            continue
        gap_s = (c_start - t_end).total_seconds()
        if gap_s < -120 or gap_s > 45 * 60:
            continue
        c_proc = int(((c.get("classifier") or {}).get("records") or {}).get("processed") or 0)
        if expected_new > 0 and c_proc < max(1, int(expected_new * 0.5)):
            continue
        matches.append((abs(gap_s), c))
    if matches:
        matches.sort(key=lambda item: item[0])
        return matches[0][1]
    return None


def _norm_pub_name(name: str) -> str:
    n = str(name or "").strip()
    if n == "CNA TODAY":
        return "CNA"
    return n


EXECUTION_TYPE_LABELS: dict[str, str] = {
    "scheduled": "Scheduled Weekly",
    "manual_backfill": "Manual Backfill (Weekly)",
    "huginn_backfill_recovery": "Huginn Historical Recovery",
    "manual_classifier": "Classifier Only",
    "remediation": "Remediation",
    "preflight_only": "Preflight Only",
    "dry_run": "Dry Run",
    "verification": "Verification",
    "unknown": "Manual Execution",
}

NON_SCRAPER_EXECUTION_TYPES: frozenset[str] = frozenset(
    {"huginn_backfill_recovery", "manual_classifier", "preflight_only", "dry_run", "remediation", "verification"}
)


def infer_execution_type(run_row: dict[str, Any]) -> str:
    explicit = str(run_row.get("execution_type") or "").strip().lower()
    mode = str(run_row.get("mode") or "").strip().lower()
    rid = str(run_row.get("pipeline_run_id") or "").strip().lower()
    if explicit:
        return explicit
    if "huginn" in rid or mode == "huginn_backfill_recovery":
        return "huginn_backfill_recovery"
    if mode == "remediation" or rid.startswith("remediation"):
        return "remediation"
    if mode == "verification" or rid.startswith(("verify", "verif")):
        return "verification"
    if mode == "preflight_only":
        return "preflight_only"
    if mode == "dry_run":
        return "dry_run"
    if mode == "classifier_only" or rid.startswith("clf_"):
        return "manual_classifier"
    started = _to_utc_dt(run_row.get("started_at"))
    if run_row.get("workflow_execution_id"):
        return "scheduled"
    if started is not None:
        sgt_start = started.astimezone(SGT)
        # Normal Cloud Scheduler weekly job fires Monday 00:00 SGT (+/- 30 min)
        if sgt_start.weekday() == 0 and sgt_start.hour == 0 and sgt_start.minute <= 30:
            return "scheduled"
        return "manual_backfill"
    return "unknown"


def compute_gemini_cost_breakdown(
    gemini_usage: dict[str, Any] | None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Compute transparent Vertex AI token and Search Grounding cost breakdown."""
    model = (model_name or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    rates = GEMINI_PRICING_BY_MODEL.get(model, GEMINI_PRICING_BY_MODEL[DEFAULT_GEMINI_MODEL])
    u = gemini_usage or {}

    in_tok = int(u.get("input_tokens") or 0)
    out_tok = int(u.get("output_tokens") or 0)
    think_tok = int(u.get("thinking_tokens") or 0)
    cached_tok = int(u.get("cached_tokens") or 0)
    grounded_prompts = int(u.get("grounded_prompts_billed") or 0)
    search_queries = int(u.get("grounding_search_queries") or 0)
    calls = int(u.get("gemini_calls") or 0)

    billable_in_tok = max(0, in_tok - cached_tok)
    token_cost_usd = (
        (billable_in_tok / 1_000_000.0) * rates["input_per_1m_usd"]
        + (cached_tok / 1_000_000.0) * rates["cached_input_per_1m_usd"]
        + ((out_tok + think_tok) / 1_000_000.0) * rates["output_per_1m_usd"]
    )
    gross_grounding_usd = (grounded_prompts / 1000.0) * rates["grounding_per_1k_prompts_usd"]
    # Grounding provides 1,500 free prompts/day shared across Flash models on GCP project.
    free_limit = int(rates["grounding_daily_free_prompts"])
    billable_prompts_est = max(0, grounded_prompts - free_limit)
    est_net_grounding_usd = (billable_prompts_est / 1000.0) * rates["grounding_per_1k_prompts_usd"]

    has_usage = bool(u)
    return {
        "available": has_usage,
        "basis": "estimated" if has_usage else "unavailable",
        "pricing_version": VERTEX_PRICING_VERSION,
        "model": model,
        "gemini_calls": calls,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "thinking_tokens": think_tok,
        "cached_tokens": cached_tok,
        "grounding_search_queries": search_queries,
        "grounded_prompts_billed": grounded_prompts,
        "grounding_daily_free_quota": free_limit,
        "token_cost_usd": round(token_cost_usd, 6) if has_usage else None,
        "gross_grounding_usd": round(gross_grounding_usd, 6) if has_usage else None,
        "estimated_billable_grounding_usd": round(est_net_grounding_usd, 6) if has_usage else None,
        "estimated_total_usd": round(token_cost_usd + est_net_grounding_usd, 6) if has_usage else None,
        "max_with_gross_grounding_usd": round(token_cost_usd + gross_grounding_usd, 6) if has_usage else None,
    }


def compute_bq_cost_breakdown(
    ing_bq: dict[str, Any] | None,
    clf_bq: dict[str, Any] | None,
    huginn_tel: dict[str, Any] | None = None,
) -> dict[str, Any]:
    has_ing = bool(ing_bq) and "bytes_billed" in (ing_bq or {})
    has_clf = bool(clf_bq) and "bytes_billed" in (clf_bq or {})
    ing_billed_pos = int((ing_bq or {}).get("bytes_billed") or 0) > 0
    has_hug_fallback = (
        not (has_ing and ing_billed_pos)
        and isinstance(huginn_tel, dict)
        and "bq_bytes_billed" in huginn_tel
        and int(huginn_tel.get("bq_bytes_billed") or 0) > 0
    )
    if not (has_ing or has_clf or has_hug_fallback):
        return {
            "available": False,
            "basis": "unavailable",
            "bytes_processed": None,
            "bytes_billed": None,
            "query_count": None,
            "estimated_usd": None,
        }
    bytes_proc = int((ing_bq or {}).get("bytes_processed") or 0) + int((clf_bq or {}).get("bytes_processed") or 0)
    bytes_bill = int((ing_bq or {}).get("bytes_billed") or 0) + int((clf_bq or {}).get("bytes_billed") or 0)
    q_count = int((ing_bq or {}).get("query_count") or 0) + int((clf_bq or {}).get("query_count") or 0)
    if has_hug_fallback and huginn_tel:
        bytes_proc += int(huginn_tel.get("bq_bytes_processed") or 0)
        bytes_bill += int(huginn_tel.get("bq_bytes_billed") or 0)
        q_count += int(huginn_tel.get("bq_query_count") or 0)
    est_usd = (bytes_bill / BIGQUERY_BYTES_PER_TIB) * BIGQUERY_ON_DEMAND_USD_PER_TIB
    return {
        "available": True,
        "basis": "estimated_before_free_tier",
        "bytes_processed": bytes_proc,
        "bytes_billed": bytes_bill,
        "query_count": q_count,
        "estimated_usd": round(est_usd, 6),
    }


def _normalize_huginn_summary(
    huginn_raw: dict[str, Any] | None,
    *,
    missed_content_rate: dict[str, Any] | None = None,
    execution_type: str | None = None,
    latest_huginn_recovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Always return a clean, structured Huginn discovery summary without fake zero counts pre-run."""
    raw = dict(huginn_raw) if isinstance(huginn_raw, dict) and huginn_raw else {}
    has_telemetry = bool(raw) and (
        raw.get("enabled") is not None or raw.get("status") is not None or raw.get("huginn_rows_scanned") is not None
    )
    if not has_telemetry:
        is_historical_pre_huginn = execution_type in ("scheduled", "manual_backfill")
        note = (
            "This collection window executed prior to permanent weekly Huginn integration; no Huginn scan ran inside this execution."
            if is_historical_pre_huginn
            else "Configured in weekly ingestion (huginn_discovery.py); awaiting execution on selected run."
        )
        return {
            "enabled": True,
            "has_telemetry": False,
            "status": "SKIPPED" if is_historical_pre_huginn else "PENDING",
            "source_table": "asiaone-generative-ai.huginn_social_monitoring.mastertable_articles",
            "social_posts_table": "asiaone-generative-ai.huginn_social_monitoring.mastertable_posts",
            "lookback_days": 14,
            "huginn_rows_scanned": None,
            "already_in_bim": None,
            "absent_from_bim": None,
            "screened_candidates": None,
            "tier1_confirmed": None,
            "tier2_confirmed": None,
            "tier3_checked": None,
            "tier3_confirmed": None,
            "confirmed_sponsored": None,
            "added": None,
            "updated": None,
            "rejected_non_sponsored": None,
            "social_posts_scanned": None,
            "social_links_matched": None,
            "social_sponsored_links": None,
            "social_discovered_candidates": None,
            "social_discovered_confirmed": None,
            "social_attributed_records": None,
            "bq_bytes_processed": None,
            "bq_bytes_billed": None,
            "bq_query_count": None,
            "attributable_bq_usd": None,
            "missed_content_rate": missed_content_rate,
            "latest_recovery_reference": latest_huginn_recovery,
            "error": None,
            "note": note,
        }

    bq_billed = raw.get("bq_bytes_billed")
    bq_proc = raw.get("bq_bytes_processed")
    bq_queries = raw.get("bq_query_count")
    attr_bq_usd = (
        round((int(bq_billed) / BIGQUERY_BYTES_PER_TIB) * BIGQUERY_ON_DEMAND_USD_PER_TIB, 6)
        if isinstance(bq_billed, (int, float))
        else None
    )
    raw.setdefault("enabled", True)
    raw["has_telemetry"] = True
    raw.setdefault("status", "UNKNOWN")
    raw.setdefault("source_table", "asiaone-generative-ai.huginn_social_monitoring.mastertable_articles")
    raw.setdefault("social_posts_table", "asiaone-generative-ai.huginn_social_monitoring.mastertable_posts")
    raw["bq_bytes_billed"] = int(bq_billed) if isinstance(bq_billed, (int, float)) else None
    raw["bq_bytes_processed"] = int(bq_proc) if isinstance(bq_proc, (int, float)) else None
    raw["bq_query_count"] = int(bq_queries) if isinstance(bq_queries, (int, float)) else None
    raw["attributable_bq_usd"] = attr_bq_usd
    conf_cnt = raw.get("confirmed_sponsored")
    added_cnt = raw.get("added")
    if isinstance(conf_cnt, int) and isinstance(added_cnt, int):
        excluded_cnt = max(0, conf_cnt - added_cnt)
        raw["confirmed_vs_merged"] = {
            "confirmed_sponsored": conf_cnt,
            "merged_to_bim": added_cnt,
            "excluded_on_merge": excluded_cnt,
            "note": (
                f"{conf_cnt} confirmed candidates detected during scan -> {added_cnt} unique new records merged into BigQuery sponsors "
                f"({excluded_cnt} excluded/deduplicated at merge)."
                if excluded_cnt > 0
                else f"{conf_cnt} confirmed candidates detected and {added_cnt} merged cleanly."
            ),
        }
    raw["url_connector_definitions"] = {
        "social_links_matched": "All social posts linking to monitored publisher article URLs (editorial + sponsored).",
        "social_sponsored_links": "Social posts containing explicit sponsorship disclosure phrasing linked to publisher articles.",
        "social_discovered_candidates": "Social-linked publisher URLs absent from BIM and screened for article confirmation.",
        "social_discovered_confirmed": "Previously missing sponsored articles discovered via social posts and added to BIM.",
        "social_attributed_records": "Confirmed records whose missing article sponsor name was backfilled from the linked social post.",
    }
    raw["social_discovered_posts"] = raw.get("social_discovered_candidates")
    raw["social_posts_added"] = raw.get("social_discovered_confirmed")
    raw["missed_content_rate"] = missed_content_rate
    raw["latest_recovery_reference"] = latest_huginn_recovery
    return raw


def _extract_legacy_website_sources(web_json: dict[str, Any]) -> dict[str, dict[str, Any]]:
    pubs = web_json.get("publishers") or {}
    out: dict[str, dict[str, Any]] = {}
    for raw_pub, st in pubs.items():
        if not isinstance(st, dict):
            continue
        pub = _norm_pub_name(raw_pub)
        raw_status = str(st.get("status") or "UNKNOWN").upper()
        norm_status = (
            "FAILED"
            if raw_status == "FAILED"
            else ("SUCCEEDED_ZERO" if int(st.get("raw") or 0) == 0 else "SUCCEEDED")
        )
        out[pub] = {
            "source_type": "website",
            "status": norm_status,
            "raw_items": int(st.get("raw") or 0),
            "parsed_items": int(st.get("valid") or 0),
            "eligible_sponsored": int(st.get("valid") or 0),
            "new_records": None,
            "updated_records": None,
            "unchanged_records": None,
            "duplicates": int(st.get("incoming_duplicates") or 0),
            "filtered_rejected": int(st.get("skipped") or 0),
            "invalid_dates": 0,
            "outside_window": 0,
            "missing_titles": 0,
            "missing_urls": 0,
            "missing_original_sponsors": 0,
            "malformed_sponsor_labels": 0,
            "excessive_text_sponsor_labels": 0,
            "apify_run_id": st.get("apify_run_id"),
            "duration_s": st.get("duration_s"),
            "usage_usd": st.get("usage_usd"),
            "error": st.get("error"),
        }
    return out


def normalize_run_record(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an ingestion_runs row across both V2.5 telemetry_json and legacy columns."""
    tel = _safe_json(raw.get("telemetry_json"))
    web_json = _safe_json(raw.get("website_stats_json"))
    meta_json = _safe_json(raw.get("meta_stats_json"))
    tg_json = _safe_json(raw.get("telegram_stats_json"))
    apify_runs = _safe_json(raw.get("apify_runs_json"))

    ing_tel = tel.get("ingestion") or {}
    clf_tel = tel.get("classifier") or {}
    sources_tel = tel.get("sources") or {}
    huginn_tel = tel.get("huginn_discovery") or None

    started_dt = _to_utc_dt(raw.get("started_at"))
    completed_dt = _to_utc_dt(raw.get("completed_at"))
    duration_s = ing_tel.get("duration_s")
    if duration_s is None and started_dt and completed_dt:
        duration_s = round(max(0.0, (completed_dt - started_dt).total_seconds()), 2)

    exec_type = infer_execution_type(raw)
    status = str(raw.get("status") or "UNKNOWN").upper()
    sources_skipped_exec = exec_type in NON_SCRAPER_EXECUTION_TYPES

    def _clear_unmeasured_counts(sdict: dict[str, Any], target_status: str) -> dict[str, Any]:
        cleaned = dict(sdict)
        cleaned["status"] = target_status
        for k in (
            "raw_items",
            "parsed_items",
            "eligible_sponsored",
            "new_records",
            "updated_records",
            "unchanged_records",
            "duplicates",
            "filtered_rejected",
            "invalid_dates",
            "outside_window",
            "missing_titles",
            "missing_urls",
            "missing_original_sponsors",
            "cta_matchable_records",
            "post_recovery_missing_sponsors",
            "malformed_sponsor_labels",
            "excessive_text_sponsor_labels",
        ):
            cleaned[k] = None
        return cleaned

    def _normalize_source_entry(sdict: dict[str, Any]) -> dict[str, Any]:
        out = dict(sdict)
        st_raw = str(out.get("status") or "").strip().upper()
        has_run_proof = bool(
            out.get("apify_run_id")
            or isinstance(out.get("usage_usd"), (int, float))
            or isinstance(out.get("duration_s"), (int, float))
        )
        # During Huginn-only recovery / classifier-only / preflight / dry-run / remediation runs where Apify
        # did not actually run (including legacy telemetry where NOT_RUN Meta/Telegram was written as SUCCEEDED_ZERO with 0),
        # mark unexecuted sources explicitly as SKIPPED (Not Required) with None counts rather than 0 / SUCCEEDED_ZERO.
        if sources_skipped_exec and not has_run_proof and (not out.get("raw_items") or st_raw in ("NOT_RUN", "SKIPPED", "SUCCEEDED_ZERO", "UNKNOWN", "")):
            return _clear_unmeasured_counts(out, "SKIPPED")
        if st_raw in ("SKIPPED", "NOT_REQUIRED"):
            return _clear_unmeasured_counts(out, "SKIPPED")
        if st_raw in ("NOT_RUN", "NOT_RECORDED", ""):
            if sources_skipped_exec:
                return _clear_unmeasured_counts(out, "SKIPPED")
            return _clear_unmeasured_counts(out, "NOT_RUN" if status in ("FAILED", "PARTIAL_FAILURE") or not has_run_proof else "UNAVAILABLE")
        if st_raw in ("UNAVAILABLE", "UNKNOWN"):
            return _clear_unmeasured_counts(out, "UNAVAILABLE")
        if st_raw == "FAILED":
            out["status"] = "FAILED"
            return out
        if st_raw in ("SUCCEEDED", "SUCCESS"):
            if out.get("raw_items") is None and out.get("eligible_sponsored") is None:
                return _clear_unmeasured_counts(out, "UNAVAILABLE")
            out["status"] = "SUCCEEDED_ZERO" if int(out.get("raw_items") or 0) == 0 and int(out.get("eligible_sponsored") or 0) == 0 else "SUCCEEDED"
            return out
        if st_raw == "SUCCEEDED_ZERO":
            out["status"] = "SUCCEEDED_ZERO"
            return out
        out["status"] = "UNAVAILABLE"
        return _clear_unmeasured_counts(out, "UNAVAILABLE")

    # Merge sources cleanly (V2.5 structured telemetry preferred, fallback to legacy JSON)
    sources: dict[str, dict[str, Any]] = {}
    if sources_tel:
        for k, v in sources_tel.items():
            if isinstance(v, dict):
                sources[_norm_pub_name(k)] = _normalize_source_entry(v)
    else:
        for k, v in _extract_legacy_website_sources(web_json).items():
            sources[k] = _normalize_source_entry(v)
        if meta_json:
            m_st = str(meta_json.get("status") or "").strip().upper()
            if m_st in ("NOT_RUN", "SKIPPED") or (sources_skipped_exec and not (apify_runs.get("meta") or {}).get("apify_run_id")):
                sources["Meta Ads"] = _clear_unmeasured_counts({"source_type": "meta"}, "SKIPPED" if sources_skipped_exec else "NOT_RUN")
            else:
                m_raw = int(meta_json.get("raw") or 0)
                sources["Meta Ads"] = {
                    "source_type": "meta",
                    "status": "FAILED" if meta_json.get("error") else ("SUCCEEDED_ZERO" if m_raw == 0 else "SUCCEEDED"),
                    "raw_items": m_raw,
                    "parsed_items": int(meta_json.get("valid") or 0),
                    "eligible_sponsored": int(meta_json.get("valid") or 0),
                    "new_records": meta_json.get("added"),
                    "updated_records": meta_json.get("updated"),
                    "unchanged_records": meta_json.get("unchanged"),
                    "duplicates": int(meta_json.get("incoming_duplicates") or 0),
                    "filtered_rejected": int(meta_json.get("skipped") or 0),
                    "apify_run_id": (apify_runs.get("meta") or {}).get("apify_run_id"),
                    "usage_usd": (apify_runs.get("meta") or {}).get("usage_usd"),
                    "duration_s": (apify_runs.get("meta") or {}).get("duration_s"),
                    "error": meta_json.get("error"),
                }
        if tg_json:
            t_st = str(tg_json.get("status") or "").strip().upper()
            if t_st in ("NOT_RUN", "SKIPPED") or (sources_skipped_exec and not (apify_runs.get("telegram") or {}).get("apify_run_id")):
                sources["Telegram"] = _clear_unmeasured_counts({"source_type": "telegram"}, "SKIPPED" if sources_skipped_exec else "NOT_RUN")
            else:
                t_raw = int(tg_json.get("raw_returned") or 0)
                sources["Telegram"] = {
                    "source_type": "telegram",
                    "status": "FAILED" if tg_json.get("error") else ("SUCCEEDED_ZERO" if t_raw == 0 else "SUCCEEDED"),
                    "raw_items": t_raw,
                    "parsed_items": int(tg_json.get("inside_window") or tg_json.get("valid_normalized") or 0),
                    "eligible_sponsored": int(tg_json.get("valid_normalized") or 0),
                    "new_records": tg_json.get("added"),
                    "updated_records": tg_json.get("updated"),
                    "unchanged_records": tg_json.get("unchanged"),
                    "duplicates": int(tg_json.get("raw_duplicates") or 0),
                    "filtered_rejected": int(tg_json.get("skipped") or 0),
                    "outside_window": int(tg_json.get("outside_window") or 0),
                    "cta_matchable_records": tg_json.get("cta_matchable_records"),
                    "post_recovery_missing_sponsors": tg_json.get("post_recovery_missing_sponsors"),
                    "apify_run_id": (apify_runs.get("telegram") or {}).get("apify_run_id"),
                    "usage_usd": (apify_runs.get("telegram") or {}).get("usage_usd"),
                    "duration_s": (apify_runs.get("telegram") or {}).get("duration_s"),
                    "error": tg_json.get("error"),
                }

    # Backfill Apify run IDs/usage from apify_runs_json if missing in source dict
    web_run_map = {_norm_pub_name(k): v for k, v in (apify_runs.get("website_publishers") or {}).items() if isinstance(v, dict)}
    for pub, sdict in sources.items():
        ref = web_run_map.get(pub) if pub in web_run_map else apify_runs.get("meta" if pub == "Meta Ads" else ("telegram" if pub == "Telegram" else ""), {})
        if isinstance(ref, dict):
            sdict.setdefault("apify_run_id", ref.get("apify_run_id"))
            if sdict.get("usage_usd") is None and ref.get("usage_usd") is not None:
                sdict["usage_usd"] = ref.get("usage_usd")
            if sdict.get("duration_s") is None and ref.get("duration_s") is not None:
                sdict["duration_s"] = ref.get("duration_s")

    # Summary totals across web + meta + telegram
    new_web = web_json.get("added")
    new_meta = meta_json.get("added")
    new_tg = tg_json.get("added")
    if all(x is None for x in (new_web, new_meta, new_tg)) and sources:
        known_new = [int(s["new_records"]) for s in sources.values() if isinstance(s.get("new_records"), (int, float))]
        total_new = sum(known_new) if known_new else None
    else:
        total_new = int(new_web or 0) + int(new_meta or 0) + int(new_tg or 0)

    upd_web = web_json.get("updated")
    upd_meta = meta_json.get("updated")
    upd_tg = tg_json.get("updated")
    if all(x is None for x in (upd_web, upd_meta, upd_tg)):
        known_upd = [int(s["updated_records"]) for s in sources.values() if isinstance(s.get("updated_records"), (int, float))]
        total_updated = sum(known_upd) if known_upd else None
    else:
        total_updated = int(upd_web or 0) + int(upd_meta or 0) + int(upd_tg or 0)

    total_eligible = (
        int(web_json.get("valid") or 0)
        + int(meta_json.get("valid") or 0)
        + int(tg_json.get("valid_normalized") or 0)
    )
    if total_eligible == 0 and sources:
        total_eligible = sum(int(s.get("eligible_sponsored") or 0) for s in sources.values())

    # Costs
    apify_cost = ing_tel.get("apify_cost_usd")
    apify_complete = bool(ing_tel.get("apify_cost_complete")) if "apify_cost_complete" in ing_tel else False
    if apify_cost is None and sources:
        vals = [float(s["usage_usd"]) for s in sources.values() if isinstance(s.get("usage_usd"), (int, float))]
        ran_cnt = sum(1 for s in sources.values() if s.get("status") not in (None, "NOT_RUN"))
        if vals:
            apify_cost = round(sum(vals), 6)
            apify_complete = ran_cnt > 0 and len(vals) == ran_cnt

    gemini_cost = compute_gemini_cost_breakdown(clf_tel.get("gemini_usage"), clf_tel.get("gemini_model"))
    bq_cost = compute_bq_cost_breakdown(ing_tel.get("bigquery"), clf_tel.get("bigquery"), huginn_tel=huginn_tel)

    known_cost_parts: list[float] = []
    if isinstance(apify_cost, (int, float)):
        known_cost_parts.append(float(apify_cost))
    if isinstance(gemini_cost.get("estimated_total_usd"), (int, float)):
        known_cost_parts.append(float(gemini_cost["estimated_total_usd"]))
    if isinstance(bq_cost.get("estimated_usd"), (int, float)):
        known_cost_parts.append(float(bq_cost["estimated_usd"]))

    if isinstance(apify_cost, (int, float)) and apify_complete and gemini_cost["available"] and bq_cost["available"]:
        total_cost_basis = "actual_plus_estimated"
    elif known_cost_parts:
        total_cost_basis = "partial"
    else:
        total_cost_basis = "unavailable"

    succeeded_sources = sum(1 for p in EXPECTED_SOURCES if (sources.get(p["publisher"]) or {}).get("status") in ("SUCCEEDED", "SUCCEEDED_ZERO"))
    failed_sources = [p["publisher"] for p in EXPECTED_SOURCES if (sources.get(p["publisher"]) or {}).get("status") == "FAILED"]

    return {
        "pipeline_run_id": raw.get("pipeline_run_id"),
        "mode": raw.get("mode"),
        "execution_type": exec_type,
        "workflow_execution_id": raw.get("workflow_execution_id"),
        "status": status,
        "started_at": raw.get("started_at"),
        "started_at_utc_iso": started_dt.isoformat() if started_dt else None,
        "started_at_sgt": fmt_sgt(raw.get("started_at")),
        "completed_at": raw.get("completed_at"),
        "completed_at_utc_iso": completed_dt.isoformat() if completed_dt else None,
        "completed_at_sgt": fmt_sgt(raw.get("completed_at")),
        "duration_s": duration_s,
        "window_start_sgt": fmt_sgt(raw.get("window_start")),
        "window_end_sgt": fmt_sgt(raw.get("window_end")),
        "window_start_utc": _to_utc_dt(raw.get("window_start")),
        "window_end_utc": _to_utc_dt(raw.get("window_end")),
        "error_message": _sanitize_log_text(raw.get("error_message")) if raw.get("error_message") else None,
        "total_eligible": total_eligible,
        "new_records": total_new,
        "updated_records": total_updated,
        "succeeded_sources_count": succeeded_sources,
        "failed_sources": failed_sources,
        "sources": sources,
        "classifier": clf_tel,
        "ingestion_meta": ing_tel,
        "huginn_discovery": huginn_tel,
        "cost": {
            "apify_usd": apify_cost,
            "apify_complete": apify_complete,
            "apify_basis": "actual" if (isinstance(apify_cost, (int, float)) and apify_complete) else ("partial" if isinstance(apify_cost, (int, float)) else "unavailable"),
            "gemini": gemini_cost,
            "bigquery": bq_cost,
            "combined_known_usd": round(sum(known_cost_parts), 6) if known_cost_parts else None,
            "combined_basis": total_cost_basis,
        },
        "has_v25_telemetry": bool(tel),
    }


def _build_classifier_tier_breakdown(method_counts: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(method_counts, dict) or not method_counts:
        return []
    buckets = {
        "Exact / Deterministic (Tier 1-2)": 0,
        "Alias / Regex Match (Tier 3)": 0,
        "Fuzzy Match (Tier 4)": 0,
        "Grounded Research / Recovery (Tier 5-6)": 0,
        "Unresolved / Missing Disclosure": 0,
        "Error / Legacy Fallback": 0,
    }
    for method, raw_cnt in method_counts.items():
        cnt = int(raw_cnt or 0)
        m_low = str(method or "").lower()
        if str(method) in LEGACY_UNEXPECTED_METHODS or "error fallback" in m_low or "(no ai)" in m_low:
            buckets["Error / Legacy Fallback"] += cnt
        elif "missing disclosure" in m_low or "unresolved" in m_low:
            buckets["Unresolved / Missing Disclosure"] += cnt
        elif "tier 5" in m_low or "tier 6" in m_low or "grounded" in m_low or "recovered" in m_low:
            buckets["Grounded Research / Recovery (Tier 5-6)"] += cnt
        elif "tier 4" in m_low or "rapidfuzz" in m_low or "fuzzy" in m_low:
            buckets["Fuzzy Match (Tier 4)"] += cnt
        elif "tier 3" in m_low or "alias" in m_low or "regex" in m_low:
            buckets["Alias / Regex Match (Tier 3)"] += cnt
        else:
            buckets["Exact / Deterministic (Tier 1-2)"] += cnt
    return [{"label": k, "count": v} for k, v in buckets.items() if v > 0]


def _enrich_classifier_summary(
    clf: dict[str, Any] | None,
    *,
    source_run_id: str | None = None,
    attribution: str = "unavailable",
) -> dict[str, Any]:
    if not clf:
        return {
            "available": False,
            "execution_status": "unknown",
            "quality_status": "unknown",
            "quality_eval_status": "unevaluated",
            "source_run_id": source_run_id,
            "attribution": "unavailable",
            "eval_note": (
                "No classifier runtime telemetry attached to this execution. "
                "Labeled precision/recall requires an explicit benchmark set."
            ),
            "tier_breakdown": [],
        }
    enriched = dict(clf)
    enriched["available"] = True
    enriched["execution_status"] = "failed" if str(clf.get("status") or "").lower() != "completed" else "success"
    enriched["quality_status"] = "telemetry_available"
    enriched["quality_eval_status"] = "unevaluated"
    enriched["source_run_id"] = source_run_id
    enriched["attribution"] = attribution
    enriched["tier_breakdown"] = _build_classifier_tier_breakdown(clf.get("method_counts"))
    enriched["eval_note"] = (
        "Execution succeeded with BIMV22Matcher runtime telemetry. "
        "Labeled precision/recall benchmark remains unevaluated."
    )
    return enriched


def check_weekly_schedule_status(
    normalized_runs: list[dict[str, Any]],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Detect latest expected Monday 00:00 SGT run, grace period, missed runs, and backfill recovery."""
    now = now_utc or datetime.now(timezone.utc)
    now_sgt = now.astimezone(SGT)
    days_since_monday = now_sgt.weekday()
    latest_monday_sgt = (now_sgt - timedelta(days=days_since_monday)).replace(hour=0, minute=0, second=0, microsecond=0)
    grace_cutoff_sgt = latest_monday_sgt + timedelta(minutes=WEEKLY_COMPLETION_GRACE_MINUTES)

    # Expected reporting window for latest_monday_sgt is [latest_monday_sgt - 7d, latest_monday_sgt)
    target_win_start_utc = (latest_monday_sgt - timedelta(days=7)).astimezone(timezone.utc)
    target_win_end_utc = latest_monday_sgt.astimezone(timezone.utc)

    scheduled_ok = False
    scheduled_failed = False
    backfill_recovered = False
    covering_backfill_id: str | None = None
    scheduled_run_id: str | None = None

    for r in normalized_runs:
        if r["execution_type"] in ("dry_run", "preflight_only", "manual_classifier"):
            continue
        st_dt = _to_utc_dt(r.get("started_at"))
        ws = r.get("window_start_utc")
        we = r.get("window_end_utc")

        if r["execution_type"] == "scheduled" and st_dt is not None:
            st_sgt = st_dt.astimezone(SGT)
            # Run started on latest Monday (between 00:00 SGT and 12:00 SGT) or explicitly covers target window
            same_monday = abs((st_sgt - latest_monday_sgt).total_seconds()) <= 12 * 3600
            same_window = ws == target_win_start_utc and we == target_win_end_utc
            if same_monday or same_window:
                scheduled_run_id = r["pipeline_run_id"]
                if r["status"] == "SUCCESS":
                    scheduled_ok = True
                elif r["status"] in ("FAILED", "PARTIAL_FAILURE"):
                    scheduled_failed = True

        if r["execution_type"] == "manual_backfill" and r["status"] == "SUCCESS" and ws and we:
            # Backfill covers target weekly window
            if ws <= target_win_start_utc and we >= target_win_end_utc:
                backfill_recovered = True
                covering_backfill_id = r["pipeline_run_id"]

    # Also compute previous week status in case latest Monday is still inside grace window
    is_past_grace = now_sgt >= grace_cutoff_sgt
    missed_unrecovered = bool(is_past_grace and not scheduled_ok and not backfill_recovered)
    missed_but_recovered = bool(not scheduled_ok and backfill_recovered)

    next_monday_sgt = latest_monday_sgt + timedelta(days=7)
    return {
        "latest_expected_monday_sgt": latest_monday_sgt.strftime("%Y-%m-%d %H:%M SGT"),
        "grace_cutoff_sgt": grace_cutoff_sgt.strftime("%Y-%m-%d %H:%M SGT"),
        "next_scheduled_sgt": next_monday_sgt.strftime("%Y-%m-%d %H:%M SGT"),
        "target_window_sgt": f"{(latest_monday_sgt - timedelta(days=7)).strftime('%Y-%m-%d')} to {(latest_monday_sgt - timedelta(days=1)).strftime('%Y-%m-%d')}",
        "is_past_grace": is_past_grace,
        "scheduled_ok": scheduled_ok,
        "scheduled_failed": scheduled_failed,
        "scheduled_run_id": scheduled_run_id,
        "backfill_recovered": backfill_recovered,
        "covering_backfill_id": covering_backfill_id,
        "missed_unrecovered": missed_unrecovered,
        "missed_but_recovered": missed_but_recovered,
    }


def _compute_source_baselines(normalized_runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Compute per-source rolling medians over prior comparable completed runs (excluding latest/dry/failed)."""
    comparable = [
        r
        for r in normalized_runs
        if r["status"] == "SUCCESS"
        and r["execution_type"] in ("scheduled", "manual_backfill")
    ]
    # Exclude the single latest comparable run when computing historical baseline against current
    history_runs = comparable[1 : 1 + BASELINE_LOOKBACK_WEEKS] if len(comparable) > 1 else []
    baselines: dict[str, dict[str, Any]] = {}
    for src in EXPECTED_SOURCES:
        pub = src["publisher"]
        vals: list[int] = []
        for r in history_runs:
            sdict = (r.get("sources") or {}).get(pub)
            if not sdict or sdict.get("status") in (None, "FAILED", "NOT_RUN"):
                continue
            vals.append(int(sdict.get("eligible_sponsored") or 0))
        med = round(float(statistics.median(vals)), 1) if vals else None
        baselines[pub] = {
            "median_records": med,
            "sample_weeks": len(vals),
            "sufficient_history": len(vals) >= BASELINE_MIN_WEEKS,
        }
    return baselines


def _build_stages_for_run(
    run: dict[str, Any] | None,
    live_stats: dict[str, Any],
    *,
    now_utc: datetime | None = None,
    is_latest: bool = False,
    separate_clf_run: dict[str, Any] | None = None,
    historical_mode: bool = False,
) -> list[dict[str, Any]]:
    now = now_utc or datetime.now(timezone.utc)
    pending_now = int(live_stats.get("pending_review_count") or 0)
    completed_now = int(live_stats.get("completed_review_count") or 0)
    oldest_pending_sgt = fmt_sgt(live_stats.get("oldest_pending_review_at"))
    oldest_pending_dt = _to_utc_dt(live_stats.get("oldest_pending_review_at"))
    oldest_pending_days = (
        round(max(0.0, (now - oldest_pending_dt).total_seconds() / 86400.0), 1)
        if oldest_pending_dt
        else None
    )
    total_retained = int(live_stats.get("total_retained_records") or 0)
    dict_count = int(live_stats.get("dictionary_count") or 0)
    latest_retained_dt = _to_utc_dt(live_stats.get("latest_retained_published_at"))
    dash_err = live_stats.get("dashboard_query_error")
    dash_stale = bool(latest_retained_dt and (now - latest_retained_dt) > timedelta(days=9))

    if historical_mode:
        dash_stage_data = {
            "status": "NA",
            "summary": "Live check only",
            "detail": "Dashboard availability reflects current serving state rather than historical runs.",
            "data_scope": "not_applicable",
            "metrics": {},
        }
    elif dash_err:
        dash_stage_data = {
            "status": "FAIL",
            "summary": "Dashboard query failed",
            "detail": _sanitize_log_text(dash_err)[:180],
            "data_scope": "live_snapshot",
            "metrics": {"service_status": "ERROR", "total_retained_records": total_retained},
        }
    elif dash_stale:
        dash_stage_data = {
            "status": "WARN",
            "summary": "Web live · data stale",
            "detail": f"Web service responding, newest retained content {fmt_sgt(latest_retained_dt) or 'unknown'} (>9d old)",
            "data_scope": "live_snapshot",
            "metrics": {
                "service_status": "SERVING_LIVE",
                "data_freshness": "STALE",
                "latest_retained_sgt": fmt_sgt(latest_retained_dt),
                "total_retained_records": total_retained,
                "dictionary_count": dict_count,
            },
        }
    else:
        dash_stage_data = {
            "status": "PASS",
            "summary": "Serving live",
            "detail": f"{total_retained} retained records · {dict_count} sponsors",
            "data_scope": "live_snapshot",
            "metrics": {
                "service_status": "SERVING_LIVE",
                "data_freshness": "CURRENT" if latest_retained_dt else "LIVE",
                "latest_retained_sgt": fmt_sgt(latest_retained_dt),
                "total_retained_records": total_retained,
                "dictionary_count": dict_count,
            },
        }

    def _assemble(stage_payloads: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sdef in MONITOR_STAGE_DEFS:
            sid = sdef["id"]
            pdata = stage_payloads.get(sid) or {}
            out.append(
                {
                    "stage_id": sid,
                    "stage": sdef["name"],
                    "short_label": sdef["short_label"],
                    "icon": sdef["icon"],
                    "description": sdef["description"],
                    "depends_on": list(sdef["depends_on"]),
                    "log_resource": sdef["log_resource"],
                    "log_job_name": sdef["log_job_name"],
                    "status": pdata.get("status", "UNKNOWN"),
                    "summary": pdata.get("summary", "Not recorded"),
                    "detail": pdata.get("detail", ""),
                    "recommended_action": pdata.get("recommended_action"),
                    "data_scope": pdata.get("data_scope", "unavailable"),
                    "started_at_sgt": pdata.get("started_at_sgt"),
                    "completed_at_sgt": pdata.get("completed_at_sgt"),
                    "duration_s": pdata.get("duration_s"),
                    "metrics": pdata.get("metrics") or {},
                }
            )
        return out

    if not run:
        return _assemble(
            {
                "trigger": {"status": "UNKNOWN", "summary": "No runs recorded"},
                "apify_preflight": {"status": "UNKNOWN", "summary": "Not recorded"},
                "source_scrapers": {"status": "UNKNOWN", "summary": "0 / 11 sources"},
                "huginn_discovery": {"status": "UNKNOWN", "summary": "Not recorded"},
                "bigquery_ingestion": {"status": "UNKNOWN", "summary": "No ingestion data"},
                "classifier": {"status": "UNKNOWN", "summary": "Telemetry unavailable"},
                "review_routing": {
                    "status": "WARN" if pending_now > REVIEW_BACKLOG_WARNING_THRESHOLD else "UNKNOWN",
                    "summary": f"{pending_now} pending",
                    "recommended_action": f"Open Human Review to clear {pending_now} pending items." if pending_now > REVIEW_BACKLOG_WARNING_THRESHOLD else None,
                    "data_scope": "live_snapshot",
                    "metrics": {"live_pending_count": pending_now, "oldest_pending_sgt": oldest_pending_sgt},
                },
                "dashboard_availability": dash_stage_data,
            }
        )

    ing_meta = run.get("ingestion_meta") or {}
    clf = run.get("classifier") or {}
    r_status = str(run.get("status") or "").upper()
    exec_type = run["execution_type"]
    err_msg = str(run.get("error_message") or "")
    err_low = err_msg.lower()

    if exec_type == "manual_classifier":
        recs = clf.get("records") or {}
        c_stat = str(clf.get("status") or "").lower()
        unexpected = clf.get("unexpected_legacy_methods") or []
        gem_usage = clf.get("gemini_usage") or {}
        gem_failed = int(gem_usage.get("failed_calls") or 0)
        err_fb = sum(v for k, v in (clf.get("method_counts") or {}).items() if "Error Fallback" in k or "(No AI)" in k)
        if r_status == "RUNNING":
            clf_status = "RUNNING"
        elif c_stat != "completed" or unexpected:
            clf_status = "FAIL"
        elif gem_failed > 0 or err_fb > 0:
            clf_status = "WARN"
        elif clf:
            clf_status = "PASS"
        else:
            clf_status = "UNKNOWN"
        routed_cnt = recs.get("routed_to_dashboard_review")
        exec_rev_status = "BLOCKED" if r_status == "FAILED" and clf_status == "BLOCKED" else ("PASS" if clf else "UNKNOWN")
        exec_rev_summary = f"{routed_cnt} routed" if routed_cnt is not None else ("Completed" if clf else "Unrecorded")
        exec_rev_detail = f"Routed {routed_cnt if routed_cnt is not None else 0} flagged records to dashboard_review."
        live_warn = bool(not historical_mode and is_latest and pending_now > REVIEW_BACKLOG_WARNING_THRESHOLD)
        rev_status = "WARN" if live_warn else exec_rev_status
        rev_summary = exec_rev_summary if historical_mode else (f"{pending_now} pending (live)" if live_warn else exec_rev_summary)
        rev_detail = (
            exec_rev_detail
            if historical_mode
            else (
                f"{pending_now} records awaiting sponsor verification (exceeds {REVIEW_BACKLOG_WARNING_THRESHOLD}-item threshold)."
                if live_warn
                else exec_rev_detail
            )
        )
        return _assemble(
            {
                "trigger": {
                    "status": "INFO",
                    "summary": "Classifier only",
                    "detail": run.get("started_at_sgt") or "",
                    "data_scope": "execution",
                    "started_at_sgt": run.get("started_at_sgt"),
                    "completed_at_sgt": run.get("completed_at_sgt"),
                    "duration_s": None,
                    "metrics": {"execution_type": exec_type, "mode": run.get("mode"), "pipeline_run_id": run.get("pipeline_run_id")},
                },
                "apify_preflight": {"status": "SKIPPED", "summary": "Not required", "detail": "Excluded in classifier-only execution.", "data_scope": "skipped"},
                "source_scrapers": {"status": "SKIPPED", "summary": "Not required", "detail": "All 11 Apify scrapers excluded in classifier-only execution.", "data_scope": "skipped"},
                "huginn_discovery": {"status": "SKIPPED", "summary": "Not required", "detail": "Huginn discovery excluded in classifier-only execution.", "data_scope": "skipped"},
                "bigquery_ingestion": {"status": "SKIPPED", "summary": "Reads existing rows", "detail": "Classifier-only run reads pending BigQuery records directly.", "data_scope": "skipped"},
                "classifier": {
                    "status": clf_status,
                    "summary": f"{recs.get('processed', 0)} processed" if clf else "Telemetry unavailable",
                    "detail": f"{recs.get('output_rows', 0)} classified via {clf.get('engine', 'BIMV22Matcher')} ({clf.get('gemini_model', DEFAULT_GEMINI_MODEL)})" if clf else "No classifier telemetry recorded.",
                    "recommended_action": "Inspect Classifier logs for legacy methods or Gemini errors." if clf_status in ("FAIL", "WARN") else None,
                    "data_scope": "execution" if clf else "unavailable",
                    "duration_s": clf.get("duration_s"),
                    "metrics": {
                        "quality_eval_status": "unevaluated",
                        "processed": recs.get("processed"),
                        "output_rows": recs.get("output_rows"),
                        "no_review": recs.get("no_review"),
                        "review_flagged": recs.get("review_flagged"),
                        "gemini_calls": gem_usage.get("gemini_calls"),
                        "gemini_failed_calls": gem_failed,
                        "grounded_research_calls": gem_usage.get("grounded_research_calls"),
                    },
                },
                "review_routing": {
                    "status": rev_status,
                    "summary": rev_summary,
                    "detail": rev_detail,
                    "recommended_action": f"Clear {pending_now} pending items in Review Queue (/review)." if rev_status == "WARN" else None,
                    "data_scope": "execution" if historical_mode else "mixed",
                    "metrics": {
                        "execution_status": exec_rev_status,
                        "execution_summary": exec_rev_summary,
                        "execution_detail": exec_rev_detail,
                        "historical_routed": routed_cnt,
                        "live_pending_count": None if historical_mode else pending_now,
                        "live_completed_count": None if historical_mode else completed_now,
                        "live_backlog_warning": live_warn,
                        "oldest_pending_sgt": None if historical_mode else oldest_pending_sgt,
                        "oldest_pending_days": None if historical_mode else oldest_pending_days,
                    },
                },
                "dashboard_availability": dash_stage_data,
            }
        )

    trigger_status = "PASS" if exec_type == "scheduled" else "INFO"
    preflight_failed = (
        "preflight" in err_low
        or "401" in err_low
        or "unauthorized" in err_low
        or ing_meta.get("preflight_ok") is False
    )
    is_huginn_only = exec_type == "huginn_backfill_recovery"
    is_preflight_only = exec_type == "preflight_only"
    is_dry_run = exec_type == "dry_run"
    is_non_scraper_run = exec_type in NON_SCRAPER_EXECUTION_TYPES

    preflight_status = (
        "SKIPPED"
        if is_huginn_only
        else (
            "FAIL"
            if preflight_failed
            else ("PASS" if (run["succeeded_sources_count"] > 0 or r_status == "SUCCESS" or r_status == "RUNNING" or is_preflight_only) else "UNKNOWN")
        )
    )

    fail_cnt = len(run["failed_sources"])
    if is_huginn_only:
        scrap_status = "SKIPPED"
        scrap_summary = "Not required (Huginn-only)"
    elif is_preflight_only or is_dry_run:
        scrap_status = "SKIPPED"
        scrap_summary = "Not required"
    elif preflight_status == "FAIL":
        scrap_status = "BLOCKED"
        scrap_summary = "Blocked by preflight"
    elif r_status == "RUNNING":
        scrap_status = "RUNNING"
        scrap_summary = f"{run['succeeded_sources_count']} / {len(EXPECTED_SOURCES)} running"
    elif (fail_cnt == len(EXPECTED_SOURCES) or r_status == "FAILED") and run["succeeded_sources_count"] == 0:
        scrap_status = "FAIL"
        scrap_summary = f"{run['succeeded_sources_count']} / {len(EXPECTED_SOURCES)} succeeded"
    elif fail_cnt > 0 or run["succeeded_sources_count"] < len(EXPECTED_SOURCES):
        scrap_status = "WARN"
        scrap_summary = f"{run['succeeded_sources_count']} / {len(EXPECTED_SOURCES)} succeeded"
    else:
        scrap_status = "PASS"
        scrap_summary = f"{run['succeeded_sources_count']} / {len(EXPECTED_SOURCES)} sources"

    h_raw = run.get("huginn_discovery") or {}
    has_h_tel = isinstance(h_raw, dict) and (
        h_raw.get("enabled") is not None or h_raw.get("status") is not None or h_raw.get("huginn_rows_scanned") is not None
    )
    h_stat_raw = str(h_raw.get("status") or "").upper() if has_h_tel else ""
    if is_preflight_only or is_dry_run or exec_type in ("remediation", "verification"):
        hug_status = "SKIPPED"
        hug_summary = "Not required"
        hug_detail = f"Huginn supplementary discovery was not part of this {EXECUTION_TYPE_LABELS.get(exec_type, exec_type)} execution."
        hug_action = None
        hug_scope = "skipped"
    elif has_h_tel:
        if h_raw.get("enabled") is False or h_stat_raw in ("SKIPPED", "DISABLED"):
            hug_status = "SKIPPED"
            hug_summary = "Not required"
            hug_detail = "Huginn supplementary discovery was disabled for this execution."
            hug_action = None
            hug_scope = "skipped"
        elif h_stat_raw in ("DEGRADED", "FAILED"):
            hug_status = "FAIL" if is_huginn_only else "WARN"
            hug_summary = "Failed" if is_huginn_only else "Degraded (Apify unaffected)"
            hug_detail = str(h_raw.get("error") or "Huginn BigQuery inventory could not be queried during ingestion.")[:180]
            hug_action = "Verify BigQuery read permissions and schema on asiaone-generative-ai.huginn_social_monitoring."
            hug_scope = "execution"
        elif h_stat_raw == "SUCCESS":
            h_conf = h_raw.get("confirmed_sponsored")
            h_add = h_raw.get("added")
            h_links = h_raw.get("social_links_matched")
            hug_status = "PASS"
            if is_huginn_only and h_add is not None:
                hug_summary = f"{h_add} recovered"
            elif h_add is not None:
                hug_summary = f"+{h_add} merged"
            elif h_conf is not None:
                hug_summary = f"{h_conf} confirmed"
            else:
                hug_summary = "Active & Healthy"
            hug_detail = (
                f"Scanned {h_raw.get('huginn_rows_scanned') or 0:,} Huginn articles and "
                f"{h_raw.get('social_posts_scanned') or 0:,} social posts ({h_links or 0:,} URL links, "
                f"{h_raw.get('social_sponsored_links') or 0:,} explicit sponsored); "
                f"{h_conf or 0} confirmed, {h_add if h_add is not None else h_conf or 0} merged to sponsors."
            )
            hug_action = None
            hug_scope = "execution"
        else:
            hug_status = "UNKNOWN"
            hug_summary = h_stat_raw or "Unknown"
            hug_detail = "Huginn discovery telemetry reported an unrecognized status."
            hug_action = None
            hug_scope = "execution"
    else:
        if preflight_status == "FAIL" or r_status == "FAILED":
            hug_status = "NOT_RUN"
            hug_summary = "Not run"
            hug_detail = "Ingestion terminated before Huginn discovery executed."
            hug_action = None
            hug_scope = "execution"
        elif r_status == "RUNNING":
            hug_status = "RUNNING"
            hug_summary = "Awaiting scan"
            hug_detail = "Ingestion execution is currently running."
            hug_action = None
            hug_scope = "execution"
        else:
            hug_status = "SKIPPED"
            hug_summary = "Pre-Huginn"
            hug_detail = "Huginn was not enabled for this collection."
            hug_action = None
            hug_scope = "skipped"

    if is_preflight_only or is_dry_run:
        bq_status = "SKIPPED"
    elif preflight_status == "FAIL" and not is_huginn_only:
        bq_status = "BLOCKED"
    elif r_status == "RUNNING":
        bq_status = "RUNNING"
    elif r_status == "SUCCESS":
        bq_status = "PASS"
    elif r_status == "PARTIAL_FAILURE":
        bq_status = "WARN"
    else:
        bq_status = "FAIL"

    effective_clf = clf
    clf_exec_run = run
    clf_attribution = "attached_to_run" if clf else "unavailable"
    if not effective_clf and separate_clf_run and separate_clf_run.get("classifier"):
        effective_clf = separate_clf_run.get("classifier")
        clf_exec_run = separate_clf_run
        clf_attribution = "separate_manual_run"

    if is_preflight_only or is_dry_run:
        clf_status = "SKIPPED"
        clf_summary = "Not required"
        clf_detail = "Classifier does not run during preflight or dry-run executions."
    elif preflight_status == "FAIL" or bq_status == "FAIL":
        clf_status = "BLOCKED" if not effective_clf else "FAIL"
        clf_summary = "Blocked by upstream" if not effective_clf else "Aborted with errors"
        clf_detail = "Classifier skipped because ingestion failed fatally."
    elif r_status == "RUNNING":
        clf_status = "RUNNING" if not effective_clf else "PASS"
        clf_summary = "Awaiting completion" if not effective_clf else f"{(effective_clf.get('records') or {}).get('processed', 0)} processed"
        clf_detail = "Ingestion run is still in progress."
    elif not effective_clf:
        clf_status = "UNKNOWN"
        clf_summary = "Telemetry unavailable"
        clf_detail = "No classifier telemetry recorded for this execution."
    else:
        c_stat = str(effective_clf.get("status") or "").lower()
        unexpected = effective_clf.get("unexpected_legacy_methods") or []
        gem_usage = effective_clf.get("gemini_usage") or {}
        gem_failed = int(gem_usage.get("failed_calls") or 0)
        err_fb = sum(v for k, v in (effective_clf.get("method_counts") or {}).items() if "Error Fallback" in k or "(No AI)" in k)
        clf_status = "FAIL" if (c_stat != "completed" or unexpected) else ("WARN" if (gem_failed > 0 or err_fb > 0) else "PASS")
        recs = effective_clf.get("records") or {}
        proc_cnt = recs.get("processed", 0)
        clf_summary = f"{proc_cnt} processed"
        if clf_attribution == "separate_manual_run" and clf_exec_run:
            clf_detail = (
                f"Classifier execution {clf_exec_run.get('pipeline_run_id')} ({clf_exec_run.get('started_at_sgt') or ''}) succeeded via {effective_clf.get('engine', 'BIMV22Matcher')} "
                f"({recs.get('output_rows', 0)} rows)."
            )
        else:
            clf_detail = f"{recs.get('output_rows', 0)} rows · {effective_clf.get('engine', 'BIMV22Matcher')}."

    _clf_recs = (effective_clf.get("records") or {}) if effective_clf else {}
    routed_cnt = _clf_recs.get("routed_to_dashboard_review")
    if routed_cnt is None:
        routed_cnt = _clf_recs.get("review_flagged")
    if clf_status == "BLOCKED":
        exec_rev_status = "BLOCKED"
        exec_rev_summary = "Blocked by upstream"
        exec_rev_detail = "Classifier did not run because ingestion failed upstream."
    elif not effective_clf:
        exec_rev_status = "UNKNOWN"
        exec_rev_summary = "Telemetry unavailable"
        exec_rev_detail = "No classifier review routing telemetry recorded for this execution."
    else:
        exec_rev_status = "PASS"
        exec_rev_summary = f"{routed_cnt if routed_cnt is not None else 0} routed"
        exec_rev_detail = f"Classifier routed {routed_cnt if routed_cnt is not None else 0} flagged record(s) to dashboard_review."

    live_backlog_info = bool(not historical_mode and is_latest and pending_now > REVIEW_BACKLOG_WARNING_THRESHOLD)
    if exec_rev_status == "BLOCKED":
        rev_status = "BLOCKED"
        rev_summary = f"Blocked · {pending_now} pending" if (not historical_mode and is_latest) else exec_rev_summary
    else:
        rev_status = exec_rev_status
        rev_summary = exec_rev_summary

    rev_detail = exec_rev_detail
    if not historical_mode and pending_now > 0:
        rev_detail = f"{exec_rev_detail} ({pending_now} items currently awaiting human review in /review.)"

    eff_new_cnt = run["new_records"]
    if is_huginn_only and not eff_new_cnt:
        h_added = (run.get("huginn_discovery") or {}).get("added")
        if h_added is not None:
            eff_new_cnt = int(h_added)
    return _assemble(
        {
            "trigger": {
                "status": trigger_status,
                "summary": "Scheduled Mon 00:00" if exec_type == "scheduled" else exec_type.replace("_", " ").title(),
                "detail": f"Launched {run.get('started_at_sgt') or ''} · Data window {fmt_sgt_date(run.get('window_start_utc')) or '-'} → {fmt_sgt_date(run.get('window_end_utc')) or '-'}",
                "data_scope": "execution",
                "started_at_sgt": run.get("started_at_sgt"),
                "completed_at_sgt": run.get("completed_at_sgt"),
                "duration_s": None,
                "metrics": {
                    "pipeline_run_id": run.get("pipeline_run_id"),
                    "execution_type": exec_type,
                    "workflow_execution_id": run.get("workflow_execution_id"),
                    "window_sgt": f"{fmt_sgt_date(run.get('window_start_utc')) or '-'} -> {fmt_sgt_date(run.get('window_end_utc')) or '-'}",
                },
            },
            "apify_preflight": {
                "status": preflight_status,
                "summary": "Not required" if preflight_status == "SKIPPED" else ("Verified" if preflight_status == "PASS" else ("Auth failed" if preflight_status == "FAIL" else "Unrecorded")),
                "detail": "Not required during Huginn-only historical recovery." if is_huginn_only else (err_msg[:180] if preflight_status == "FAIL" else "Apify API token and actor access validated."),
                "recommended_action": "Verify APIFY_API_TOKEN environment variable in Cloud Run ingestion job and retry." if preflight_status == "FAIL" else None,
                "data_scope": "skipped" if preflight_status == "SKIPPED" else "execution",
                "metrics": {
                    "preflight_ok": False if preflight_status == "FAIL" else (True if preflight_status == "PASS" else None),
                    "error": err_msg[:180] if preflight_failed else None,
                },
            },
            "source_scrapers": {
                "status": scrap_status,
                "summary": scrap_summary,
                "detail": "All 11 Apify scrapers intentionally excluded in this non-Apify execution." if (is_huginn_only or is_non_scraper_run) else f"{run['total_eligible']} eligible sponsored items collected across {len(EXPECTED_SOURCES)} sources.",
                "recommended_action": "Inspect failed or zero-output scrapers below and view ingestion logs." if scrap_status in ("FAIL", "WARN") else None,
                "data_scope": "skipped" if scrap_status == "SKIPPED" else "execution",
                "duration_s": None,
                "metrics": {
                    "succeeded_sources": None if scrap_status == "SKIPPED" else run["succeeded_sources_count"],
                    "failed_sources_count": 0 if scrap_status == "SKIPPED" else fail_cnt,
                    "failed_sources": [] if scrap_status == "SKIPPED" else list(run["failed_sources"]),
                    "total_eligible": None if scrap_status == "SKIPPED" else run["total_eligible"],
                    "apify_cost_usd": None if scrap_status == "SKIPPED" else (run.get("cost") or {}).get("apify_usd"),
                },
            },
            "huginn_discovery": {
                "status": hug_status,
                "summary": hug_summary,
                "detail": hug_detail,
                "recommended_action": hug_action,
                "data_scope": hug_scope,
                "metrics": h_raw if has_h_tel else {},
            },
            "bigquery_ingestion": {
                "status": bq_status,
                "summary": "Not required" if bq_status == "SKIPPED" else ("Blocked by preflight" if bq_status == "BLOCKED" else f"+{eff_new_cnt if eff_new_cnt is not None else 'N/A'} new"),
                "detail": "Read-only preflight/dry-run check; no BigQuery writes performed." if bq_status == "SKIPPED" else f"Merge completed with {eff_new_cnt if eff_new_cnt is not None else 0} new and {run['updated_records'] if run['updated_records'] is not None else 0} updated records.",
                "recommended_action": "Inspect BigQuery merge logs for SQL or quota errors." if bq_status in ("FAIL", "WARN") else None,
                "data_scope": "skipped" if bq_status == "SKIPPED" else ("execution" if bq_status != "BLOCKED" else "unavailable"),
                "metrics": {
                    "new_records": eff_new_cnt if is_huginn_only else run["new_records"],
                    "updated_records": run["updated_records"],
                    "total_eligible": run["total_eligible"],
                    "bq_bytes_billed": ((run.get("cost") or {}).get("bigquery") or {}).get("bytes_billed"),
                    "huginn_discovery": run.get("huginn_discovery"),
                },
            },
            "classifier": {
                "status": clf_status,
                "summary": clf_summary,
                "detail": clf_detail,
                "recommended_action": "Inspect Classifier logs for errors or legacy fallback methods." if clf_status in ("FAIL", "WARN") else None,
                "data_scope": "execution" if effective_clf else "unavailable",
                "duration_s": effective_clf.get("duration_s") if effective_clf else None,
                "metrics": {
                    "attribution": clf_attribution,
                    "quality_eval_status": "unevaluated",
                    "classifier_run_id": clf_exec_run.get("pipeline_run_id") if (effective_clf and clf_exec_run) else None,
                    "classifier_started_at_sgt": clf_exec_run.get("started_at_sgt") if (effective_clf and clf_exec_run) else None,
                    "classifier_started_at_utc_iso": clf_exec_run.get("started_at_utc_iso") if (effective_clf and clf_exec_run) else None,
                    "classifier_completed_at_utc_iso": clf_exec_run.get("completed_at_utc_iso") if (effective_clf and clf_exec_run) else None,
                    "processed": (effective_clf.get("records") or {}).get("processed") if effective_clf else None,
                    "output_rows": (effective_clf.get("records") or {}).get("output_rows") if effective_clf else None,
                    "no_review": (effective_clf.get("records") or {}).get("no_review") if effective_clf else None,
                    "review_flagged": (effective_clf.get("records") or {}).get("review_flagged") if effective_clf else None,
                    "failed_calls": (effective_clf.get("gemini_usage") or {}).get("failed_calls") if effective_clf else None,
                    "gemini_calls": (effective_clf.get("gemini_usage") or {}).get("gemini_calls") if effective_clf else None,
                    "grounded_research_calls": (effective_clf.get("gemini_usage") or {}).get("grounded_research_calls") if effective_clf else None,
                    "estimated_cost_usd": compute_gemini_cost_breakdown(
                        effective_clf.get("gemini_usage"), effective_clf.get("gemini_model")
                    ).get("estimated_total_usd") if effective_clf else None,
                },
            },
            "review_routing": {
                "status": rev_status,
                "summary": rev_summary,
                "detail": rev_detail,
                "recommended_action": None,
                "data_scope": "execution" if historical_mode else ("mixed" if effective_clf else "live_snapshot"),
                "metrics": {
                    "execution_status": exec_rev_status,
                    "execution_summary": exec_rev_summary,
                    "execution_detail": exec_rev_detail,
                    "historical_routed": routed_cnt,
                    "live_pending_count": None if historical_mode else pending_now,
                    "live_completed_count": None if historical_mode else completed_now,
                    "live_backlog_warning": False,
                    "live_backlog_info": live_backlog_info,
                    "oldest_pending_sgt": None if historical_mode else oldest_pending_sgt,
                    "oldest_pending_days": None if historical_mode else oldest_pending_days,
                },
            },
            "dashboard_availability": dash_stage_data,
        }
    )


def _build_stage_strip(
    latest_run: dict[str, Any] | None,
    latest_clf_run: dict[str, Any] | None,
    live_stats: dict[str, Any],
) -> list[dict[str, Any]]:
    return _build_stages_for_run(
        latest_run,
        live_stats,
        is_latest=True,
        separate_clf_run=latest_clf_run if (latest_run and latest_clf_run and latest_clf_run.get("pipeline_run_id") != latest_run.get("pipeline_run_id")) else None,
    )


def _detect_issues(
    *,
    latest_run: dict[str, Any] | None,
    latest_clf: dict[str, Any] | None,
    schedule_status: dict[str, Any],
    source_rows: list[dict[str, Any]],
    live_stats: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    stage_names = {s["id"]: s["name"] for s in MONITOR_STAGE_DEFS}

    def _add(
        *,
        severity: str,
        category: str,
        stage_id: str,
        title: str,
        short_message: str,
        detail: str,
        recommended_action: str | None = None,
        source: str | None = None,
        actionable: bool = True,
    ) -> None:
        item = {
            "severity": severity,
            "actionable": actionable,
            "category": category,
            "stage_id": stage_id,
            "stage_name": stage_names.get(stage_id, stage_id),
            "title": title,
            "short_message": short_message,
            "detail": detail,
            "recommended_action": recommended_action,
        }
        if source:
            item["source"] = source
        issues.append(item)

    if schedule_status["missed_unrecovered"]:
        _add(
            severity="critical",
            category="Schedule Missed",
            stage_id="trigger",
            title=f"Weekly Monday 00:00 SGT run missed ({schedule_status['latest_expected_monday_sgt']})",
            short_message=f"Weekly run missed ({schedule_status['latest_expected_monday_sgt']})",
            detail=f"No scheduled SUCCESS or covering manual backfill found past {schedule_status['grace_cutoff_sgt']} for window {schedule_status['target_window_sgt']}.",
            recommended_action="Check Cloud Scheduler / Cloud Workflows logs and trigger a manual backfill if needed.",
        )
    elif schedule_status["missed_but_recovered"]:
        _add(
            severity="info",
            actionable=False,
            category="Backfill Recovered",
            stage_id="trigger",
            title=f"Weekly window recovered via manual backfill ({schedule_status['covering_backfill_id']})",
            short_message=f"Recovered via manual backfill ({schedule_status['covering_backfill_id']})",
            detail=f"No scheduled Monday 00:00 SGT run completed for {schedule_status['target_window_sgt']}, but manual backfill covered the window cleanly.",
        )

    if latest_run:
        err_low = str(latest_run.get("error_message") or "").lower()
        preflight_failed = "preflight" in err_low or "401" in err_low
        if preflight_failed:
            _add(
                severity="critical",
                category="Apify Preflight Failure",
                stage_id="apify_preflight",
                title=f"Apify preflight failed on run {latest_run['pipeline_run_id']}",
                short_message="Apify preflight failed — blocked downstream scrapers",
                detail=(latest_run.get("error_message") or "Check APIFY_API_TOKEN and actor permissions.")[:220],
                recommended_action="Verify APIFY_API_TOKEN in Cloud Run ingestion job and inspect preflight logs.",
            )
        if latest_run["status"] == "FAILED" and not preflight_failed:
            _add(
                severity="critical",
                category="Ingestion Failure",
                stage_id="bigquery_ingestion",
                title=f"Latest run {latest_run['pipeline_run_id']} FAILED",
                short_message="Latest ingestion run failed",
                detail=(latest_run.get("error_message") or "Check Cloud Run ingestion logs.")[:220],
                recommended_action="Inspect BigQuery Ingestion logs for SQL, quota, or container errors.",
            )
        elif latest_run["status"] == "PARTIAL_FAILURE":
            failed_list = ", ".join(latest_run["failed_sources"]) or "Unknown source"
            _add(
                severity="critical",
                category="Partial Source Failure",
                stage_id="source_scrapers",
                title=f"Partial failure: {failed_list}",
                short_message=f"Failed sources: {failed_list}",
                detail=(latest_run.get("error_message") or "One or more Apify tasks failed.")[:220],
                recommended_action="Expand Source Scrapers to identify failed tasks and inspect ingestion logs.",
            )

    huginn_tel = (latest_run or {}).get("huginn_discovery") or {}
    if isinstance(huginn_tel, dict) and str(huginn_tel.get("status") or "").upper() in ("DEGRADED", "FAILED"):
        _add(
            severity="warning",
            category="Supplementary Discovery Degraded",
            stage_id="huginn_discovery",
            title="Huginn BigQuery supplementary discovery degraded",
            short_message="Huginn discovery unavailable (primary scrapers unaffected)",
            detail=str(huginn_tel.get("error") or "Huginn BigQuery inventory could not be read during ingestion.")[:220],
            recommended_action="Verify read access and schema on asiaone-generative-ai.huginn_social_monitoring.",
        )

    skip_source_anomalies = bool(latest_run and latest_run.get("execution_type") in NON_SCRAPER_EXECUTION_TYPES)
    for s in ([] if skip_source_anomalies else source_rows):
        pub = s["publisher"]
        st = s["status"]
        if st == "FAILED" and not (latest_run and latest_run["status"] == "PARTIAL_FAILURE"):
            _add(
                severity="critical",
                category="Source Failed",
                stage_id="source_scrapers",
                source=pub,
                title=f"{pub} scraper failed",
                short_message=f"{pub} scraper failed",
                detail=str(s.get("error") or "Actor/task failed"),
                recommended_action=f"Check {pub} Apify task logs and target feed availability.",
            )
        elig = int(s.get("eligible_sponsored") or 0)
        med = s.get("baseline_median_records")
        suff = bool(s.get("baseline_sufficient_history"))
        if st == "SUCCEEDED_ZERO" and suff and med is not None and med >= ZERO_RECORD_BASELINE_MIN_MEDIAN:
            _add(
                severity="warning",
                category="Zero-Record Drop",
                stage_id="source_scrapers",
                source=pub,
                title=f"{pub} returned 0 records (baseline median {med})",
                short_message=f"{pub} returned 0 records (median {med})",
                detail="Check scraper selectors, feed structure, or site layout changes.",
                recommended_action=f"Verify {pub} site structure or Apify task output for changes.",
            )
        elif (
            st == "SUCCEEDED"
            and suff
            and med is not None
            and med >= BASELINE_MIN_MEDIAN_FOR_DROP
            and elig <= med * BASELINE_VOLUME_DROP_RATIO
        ):
            _add(
                severity="warning",
                category="Volume Drop",
                stage_id="source_scrapers",
                source=pub,
                title=f"{pub} collected {elig} vs baseline median {med}",
                short_message=f"{pub} volume drop ({elig} vs median {med})",
                detail=f"Volume is <= {int(BASELINE_VOLUME_DROP_RATIO * 100)}% of {s['baseline_sample_weeks']}-week median.",
                recommended_action=f"Check {pub} scrape coverage for partial feed truncation.",
            )

        miss_sp = int(s.get("missing_original_sponsors") or 0)
        if s["source_type"] in ("website", "telegram") and elig >= MISSING_SPONSOR_MIN_RECORDS and (miss_sp / elig) >= MISSING_SPONSOR_WARNING_RATIO:
            extra_cta = ""
            if s["source_type"] == "telegram" and s.get("cta_matchable_records") is not None:
                extra_cta = f" ({int(s.get('cta_matchable_records') or 0)} CTA-recoverable; {s.get('post_recovery_missing_sponsors', '?')} still missing after recovery)."
            _add(
                severity="warning",
                category="Extraction Quality",
                stage_id="source_scrapers",
                source=pub,
                title=f"{pub} missing raw sponsor on {miss_sp}/{elig} records",
                short_message=f"{pub} missing sponsor on {miss_sp}/{elig} records",
                detail=f"Inspect scraper byline / CTA sponsor extraction rules.{extra_cta}",
                recommended_action=f"Review {pub} byline / CTA sponsor extraction rules.",
            )

        inv_d = int(s.get("invalid_dates") or 0)
        raw_i = int(s.get("raw_items") or 0)
        if raw_i >= INVALID_DATE_MIN_SAMPLES and (inv_d / raw_i) >= INVALID_DATE_WARNING_RATIO:
            _add(
                severity="warning",
                category="Date Parsing",
                stage_id="source_scrapers",
                source=pub,
                title=f"{pub} had {inv_d}/{raw_i} unparseable timestamps",
                short_message=f"{pub} unparseable timestamps ({inv_d}/{raw_i})",
                detail="Check date normalization for this publisher feed.",
                recommended_action=f"Check date parsing in {pub} extractor.",
            )

    if latest_clf and latest_clf.get("available", True):
        unexpected = latest_clf.get("unexpected_legacy_methods") or []
        method_keys = set((latest_clf.get("method_counts") or {}).keys())
        bad_methods = sorted(set(unexpected) | (method_keys & LEGACY_UNEXPECTED_METHODS))
        if bad_methods:
            _add(
                severity="critical",
                category="Classifier Regression",
                stage_id="classifier",
                title=f"Unexpected legacy methods detected: {', '.join(bad_methods)}",
                short_message=f"Legacy classifier methods detected ({', '.join(bad_methods)})",
                detail="Weekly classifier must run BIMV22Matcher exclusively. Verify deployed container digest.",
                recommended_action="Verify bim-industry-classifier container digest and re-run classification.",
            )

        recs = latest_clf.get("records") or {}
        proc = int(recs.get("processed") or 0)
        rev = int(recs.get("review_flagged") or 0)
        if proc >= HIGH_REVIEW_MIN_PROCESSED and (rev / proc) > HIGH_REVIEW_RATE_RATIO:
            mcounts = latest_clf.get("method_counts") or {}
            miss_n = sum(v for k, v in mcounts.items() if k.startswith("Missing Disclosure"))
            fuzzy_n = sum(v for k, v in mcounts.items() if "RapidFuzz" in k or "Grounded" in k or "Unresolved" in k)
            _add(
                severity="warning",
                category="High Review Workload",
                stage_id="classifier",
                title=f"Classifier flagged {rev}/{proc} rows ({round(rev * 100 / proc)}%)",
                short_message=f"High review rate ({rev}/{proc} flagged)",
                detail=f"Breakdown: {miss_n} Missing Disclosure, {fuzzy_n} Fuzzy/Grounded/Unresolved. Check if caused by new sponsors or blank bylines.",
                recommended_action="Check Classifier tier breakdown and new sponsor disclosures.",
            )
        mcounts = latest_clf.get("method_counts") or {}
        gem_failed = int((latest_clf.get("gemini_usage") or {}).get("failed_calls") or 0)
        err_fb = sum(v for k, v in mcounts.items() if "Error Fallback" in k or "(No AI)" in k)
        if gem_failed > 0 or err_fb > 0:
            _add(
                severity="warning",
                category="Classifier Quality",
                stage_id="classifier",
                title=f"Classifier hit {gem_failed} Gemini failure(s) / {err_fb} fallback row(s)",
                short_message=f"Gemini / fallback degradation ({gem_failed} errors)",
                detail="One or more Gemini classification or grounding calls failed during execution.",
                recommended_action="View Classifier logs for Gemini API errors or timeout messages.",
            )
        tot_rows = int(recs.get("output_rows") or 0)
        unres = sum(v for k, v in mcounts.items() if "Unresolved" in k or "Fallback" in k)
        if tot_rows >= HIGH_REVIEW_MIN_PROCESSED and (unres / tot_rows) >= HIGH_UNRESOLVED_RATIO:
            _add(
                severity="warning",
                category="Classifier Unresolved",
                stage_id="classifier",
                title=f"High unresolved sponsor rate: {unres}/{tot_rows}",
                short_message=f"High unresolved rate ({unres}/{tot_rows})",
                detail="Inspect Tier 6 Gemini Grounding calls and dictionary aliases.",
                recommended_action="Check Gemini Grounding logs and sponsor aliases.",
            )

    pending_now = int((live_stats or {}).get("pending_review_count") or 0)
    if pending_now > REVIEW_BACKLOG_WARNING_THRESHOLD:
        _add(
            severity="info",
            category="Review Backlog",
            stage_id="review_routing",
            title=f"Human review queue has {pending_now} awaiting items",
            short_message=f"{pending_now} awaiting editorial review",
            detail=f"Accumulated pending sponsors in /review ({pending_now} items) reflect normal new-sponsor approvals and do not indicate a pipeline failure.",
            recommended_action=f"Review queued new sponsors in /review when ready ({pending_now} pending).",
            actionable=False,
        )

    dash_err = (live_stats or {}).get("dashboard_query_error")
    latest_retained_dt = _to_utc_dt((live_stats or {}).get("latest_retained_published_at"))
    ref_now = now_utc or datetime.now(timezone.utc)
    if dash_err:
        _add(
            severity="critical",
            category="Dashboard Unavailable",
            stage_id="dashboard_availability",
            title="Dashboard BigQuery query failed",
            short_message="Dashboard data query failed",
            detail=_sanitize_log_text(dash_err)[:180],
            recommended_action="Inspect bim-dashboard Cloud Run logs and BigQuery dataset permissions.",
        )
    elif latest_retained_dt and (ref_now - latest_retained_dt) > timedelta(days=9):
        lag_days = int((ref_now - latest_retained_dt).total_seconds() // 86400)
        _add(
            severity="warning",
            category="Stale Dashboard Data",
            stage_id="dashboard_availability",
            title=f"Latest retained dashboard content is {lag_days}d old ({fmt_sgt(latest_retained_dt)})",
            short_message=f"Dashboard data stale ({lag_days}d since latest post)",
            detail="Live serving is up, but retained content lags > 9 days behind current SGT date.",
            recommended_action="Verify latest weekly ingestion merged retained records into sponsors.",
        )

    sev_rank = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda x: sev_rank.get(x["severity"], 9))
    return issues


def _build_review_quality_summary(
    latest_clf: dict[str, Any] | None,
    live_stats: dict[str, Any],
) -> dict[str, Any]:
    """Build live/latest review-rate, reason taxonomy, and per-publisher extraction failure breakdown."""
    live_reasons = live_stats.get("live_review_reasons")
    live_pubs = live_stats.get("live_publisher_quality")
    live_totals = live_stats.get("live_latest_totals") or {}

    recs = (latest_clf or {}).get("records") or {}
    if live_totals:
        total_rows = int(live_totals.get("output_rows") or 0)
        no_review_rows = int(live_totals.get("no_review_rows") or 0)
        review_rows = int(live_totals.get("review_rows") or 0)
        unique_records = int(live_totals.get("unique_records") or 0)
        cohort_label = str(live_totals.get("cohort_label") or "Latest Weekly Batch")
    else:
        total_rows = int(recs.get("output_rows") or 0)
        no_review_rows = int(recs.get("no_review") or 0)
        review_rows = int(recs.get("review_flagged") or 0)
        unique_records = int(recs.get("processed") or total_rows)
        cohort_label = "Latest Classifier Telemetry"

    review_rate_pct = round((review_rows / total_rows) * 100.0, 1) if total_rows > 0 else 0.0
    auto_resolved_pct = round((no_review_rows / total_rows) * 100.0, 1) if total_rows > 0 else 0.0

    reason_counts = dict(live_reasons) if isinstance(live_reasons, dict) else dict((latest_clf or {}).get("review_reason_breakdown") or {})
    if not reason_counts and latest_clf:
        # Derive conservative fallback from method_counts when older telemetry lacks review_reason_breakdown
        mcounts = latest_clf.get("method_counts") or {}
        reason_counts = {
            "genuine_new_sponsor": sum(v for k, v in mcounts.items() if "New Entity" in k or "Recovered Sponsor Unmatched" in k),
            "missing_original_sponsor": sum(v for k, v in mcounts.items() if k.startswith("Missing Disclosure") and "Insufficient" not in k and "Non-Sponsored" not in k),
            "missing_sponsorship_evidence": sum(v for k, v in mcounts.items() if "Insufficient Evidence" in k or "Non-Sponsored" in k),
            "existing_matching_difficulty": sum(v for k, v in mcounts.items() if "Unresolved" in k or "Fallback" in k),
            "ambiguous_identity": sum(v for k, v in mcounts.items() if "Quarantined" in k),
            "gemini_or_grounding_failure": sum(v for k, v in mcounts.items() if "Error Fallback" in k or "(No AI)" in k),
        }

    reasons = []
    for rkey, rlabel in REVIEW_REASON_LABELS.items():
        cnt = int(reason_counts.get(rkey) or 0)
        reasons.append(
            {
                "key": rkey,
                "label": rlabel,
                "count": cnt,
                "share_of_review_pct": round((cnt / review_rows) * 100.0, 1) if review_rows > 0 else 0.0,
            }
        )

    pub_rows: list[dict[str, Any]] = []
    if isinstance(live_pubs, list) and live_pubs:
        pub_rows = [dict(p) for p in live_pubs]
    elif latest_clf and isinstance(latest_clf.get("by_publisher"), dict):
        for pub, st in latest_clf["by_publisher"].items():
            rec_n = int(st.get("records") or 0)
            out_n = int(st.get("output_rows") or rec_n)
            rev_n = int(st.get("review_flagged") or 0)
            miss_raw_n = int(st.get("original_missing_sponsor") or st.get("missing_disclosure") or 0)
            pub_rows.append(
                {
                    "publisher": pub,
                    "is_asiaone": pub == "AsiaOne",
                    "records": rec_n,
                    "output_rows": out_n,
                    "review_flagged": rev_n,
                    "review_rate_pct": round((rev_n / out_n) * 100.0, 1) if out_n > 0 else 0.0,
                    "missing_original_sponsors": miss_raw_n,
                    "extraction_failure_rate_pct": round((miss_raw_n / rec_n) * 100.0, 1) if rec_n > 0 else 0.0,
                }
            )
    pub_rows.sort(key=lambda r: (0 if r.get("is_asiaone") or r.get("publisher") == "AsiaOne" else 1, -int(r.get("review_flagged") or 0), -int(r.get("records") or 0), str(r.get("publisher") or "")))

    return {
        "cohort_label": cohort_label,
        "unique_records": unique_records,
        "output_rows": total_rows,
        "no_review_rows": no_review_rows,
        "review_rows": review_rows,
        "auto_resolved_pct": auto_resolved_pct,
        "review_rate_pct": review_rate_pct,
        "target_low_pct": REVIEW_RATE_TARGET_LOW_PCT,
        "target_high_pct": REVIEW_RATE_TARGET_HIGH_PCT,
        "within_target": bool(total_rows > 0 and review_rate_pct <= REVIEW_RATE_TARGET_HIGH_PCT),
        "target_note": "Aspirational ~5-10% operational target; classification accuracy and honest new-entity/blind-ad escalation precede forcing auto-resolution.",
        "reasons": reasons,
        "by_publisher": pub_rows,
    }


def _build_source_rows_for_run(
    run: dict[str, Any] | None,
    baselines: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    run_sources_map = (run.get("sources") or {}) if run else {}
    exec_type = (run.get("execution_type") or "") if run else ""
    run_status = str((run.get("status") or "") if run else "").upper()
    rows: list[dict[str, Any]] = []
    for cfg in EXPECTED_SOURCES:
        pub = cfg["publisher"]
        s = run_sources_map.get(pub) or {}
        b = baselines.get(pub) or {"median_records": None, "sample_weeks": 0, "sufficient_history": False}
        if s.get("status"):
            src_status = str(s["status"]).upper()
        elif exec_type in NON_SCRAPER_EXECUTION_TYPES:
            src_status = "SKIPPED"
        elif run and run_status in ("FAILED", "PARTIAL_FAILURE"):
            src_status = "NOT_RUN"
        elif run:
            src_status = "UNAVAILABLE"
        else:
            src_status = "NOT_RUN"
        elig = s.get("eligible_sponsored")
        med = b["median_records"]
        delta_pct = (
            round(((elig - med) / med) * 100.0, 1)
            if (src_status in ("SUCCEEDED", "SUCCEEDED_ZERO") and isinstance(elig, (int, float)) and isinstance(med, (int, float)) and med > 0)
            else None
        )
        rows.append(
            {
                "publisher": pub,
                "is_asiaone": pub == "AsiaOne",
                "source_type": s.get("source_type") or cfg["source_type"],
                "task_ref": cfg["task_ref"],
                "status": src_status,
                "apify_run_id": s.get("apify_run_id"),
                "apify_status": s.get("apify_status"),
                "duration_s": s.get("duration_s"),
                "usage_usd": s.get("usage_usd"),
                "raw_items": s.get("raw_items"),
                "parsed_items": s.get("parsed_items"),
                "eligible_sponsored": elig,
                "new_records": s.get("new_records"),
                "updated_records": s.get("updated_records"),
                "unchanged_records": s.get("unchanged_records"),
                "duplicates": s.get("duplicates"),
                "filtered_rejected": s.get("filtered_rejected"),
                "invalid_dates": s.get("invalid_dates"),
                "outside_window": s.get("outside_window"),
                "missing_titles": s.get("missing_titles"),
                "missing_urls": s.get("missing_urls"),
                "missing_original_sponsors": s.get("missing_original_sponsors"),
                "cta_matchable_records": s.get("cta_matchable_records"),
                "post_recovery_missing_sponsors": s.get("post_recovery_missing_sponsors"),
                "malformed_sponsor_labels": s.get("malformed_sponsor_labels"),
                "excessive_text_sponsor_labels": s.get("excessive_text_sponsor_labels"),
                "earliest_valid_pub_sgt": s.get("earliest_valid_pub_sgt"),
                "latest_valid_pub_sgt": s.get("latest_valid_pub_sgt"),
                "error": _sanitize_log_text(s.get("error")) if s.get("error") else None,
                "baseline_median_records": med,
                "baseline_sample_weeks": b["sample_weeks"],
                "baseline_sufficient_history": b["sufficient_history"],
                "delta_vs_baseline_pct": delta_pct,
            }
        )
    return rows


def compute_monitor_overview_from_data(
    *,
    raw_runs: list[dict[str, Any]],
    live_stats: dict[str, Any],
    now_utc: datetime | None = None,
    days: int = 60,
    include_backfill: bool = True,
    selected_run_id: str | None = None,
) -> dict[str, Any]:
    """Pure computation engine transforming raw ingestion_runs + live metrics into the Monitor payload."""
    now = now_utc or datetime.now(timezone.utc)
    now_sgt = now.astimezone(SGT)
    cutoff_dt = now - timedelta(days=int(days))

    all_normalized = [normalize_run_record(r) for r in raw_runs]
    all_normalized.sort(key=lambda x: _to_utc_dt(x.get("started_at")) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    schedule_status = check_weekly_schedule_status(all_normalized, now_utc=now)
    baselines = _compute_source_baselines(all_normalized)

    runs_in_window = [
        r
        for r in all_normalized
        if (_to_utc_dt(r.get("started_at")) or now) >= cutoff_dt
        and (include_backfill or r["execution_type"] != "manual_backfill")
    ]

    operational_runs = [
        r for r in runs_in_window
        if r["execution_type"] not in ("dry_run", "preflight_only", "verification")
    ]
    weekly_production_runs = [
        r for r in operational_runs
        if r["execution_type"] in ("scheduled", "manual_backfill")
    ]
    ingestion_runs_in_window = [
        r for r in operational_runs
        if r["execution_type"] in ("scheduled", "manual_backfill", "huginn_backfill_recovery")
    ]
    latest_run = (
        weekly_production_runs[0]
        if weekly_production_runs
        else (
            ingestion_runs_in_window[0]
            if ingestion_runs_in_window
            else (operational_runs[0] if operational_runs else (runs_in_window[0] if runs_in_window else (all_normalized[0] if all_normalized else None)))
        )
    )
    if selected_run_id:
        selected_run = next((r for r in all_normalized if r.get("pipeline_run_id") == selected_run_id), latest_run)
    else:
        selected_run = latest_run

    latest_huginn_run = next((r for r in all_normalized if r["execution_type"] == "huginn_backfill_recovery"), None)
    latest_huginn_ref = (
        {
            "pipeline_run_id": latest_huginn_run.get("pipeline_run_id"),
            "started_at_sgt": latest_huginn_run.get("started_at_sgt"),
            "execution_type": latest_huginn_run.get("execution_type"),
            "confirmed_sponsored": (latest_huginn_run.get("huginn_discovery") or {}).get("confirmed_sponsored"),
            "added": (latest_huginn_run.get("huginn_discovery") or {}).get("added"),
        }
        if latest_huginn_run
        else None
    )

    latest_clf_run = next((r for r in all_normalized if r.get("classifier")), None)
    assoc_clf_run = _find_associated_classifier_run(selected_run, all_normalized)
    if selected_run and selected_run.get("classifier"):
        selected_clf = _enrich_classifier_summary(
            selected_run.get("classifier"),
            source_run_id=selected_run.get("pipeline_run_id"),
            attribution="attached_to_run",
        )
    elif assoc_clf_run and assoc_clf_run.get("classifier"):
        selected_clf = _enrich_classifier_summary(
            assoc_clf_run.get("classifier"),
            source_run_id=assoc_clf_run.get("pipeline_run_id"),
            attribution="separate_manual_run",
        )
    else:
        selected_clf = _enrich_classifier_summary(None)

    source_rows = _build_source_rows_for_run(selected_run, baselines)

    latest_assoc_clf = _find_associated_classifier_run(latest_run, all_normalized)
    latest_issue_clf = (
        _enrich_classifier_summary(latest_run.get("classifier"), source_run_id=latest_run.get("pipeline_run_id"), attribution="attached_to_run")
        if (latest_run and latest_run.get("classifier"))
        else (
            _enrich_classifier_summary(latest_assoc_clf.get("classifier"), source_run_id=latest_assoc_clf.get("pipeline_run_id"), attribution="separate_manual_run")
            if (latest_assoc_clf and latest_assoc_clf.get("classifier"))
            else None
        )
    )
    issues = _detect_issues(
        latest_run=latest_run,
        latest_clf=latest_issue_clf,
        schedule_status=schedule_status,
        source_rows=_build_source_rows_for_run(latest_run, baselines),
        live_stats=live_stats,
        now_utc=now,
    )
    stages = _build_stages_for_run(
        selected_run,
        live_stats,
        now_utc=now,
        is_latest=bool(not selected_run or (latest_run and selected_run.get("pipeline_run_id") == latest_run.get("pipeline_run_id"))),
        separate_clf_run=assoc_clf_run,
    )

    # Cost rollups over operational runs in window and Month-to-Date (SGT)
    apify_vals = [float(r["cost"]["apify_usd"]) for r in operational_runs if isinstance(r["cost"].get("apify_usd"), (int, float))]
    gem_vals = [float(r["cost"]["gemini"]["estimated_total_usd"]) for r in operational_runs if isinstance((r["cost"].get("gemini") or {}).get("estimated_total_usd"), (int, float))]
    bq_vals = [float(r["cost"]["bigquery"]["estimated_usd"]) for r in operational_runs if isinstance((r["cost"].get("bigquery") or {}).get("estimated_usd"), (int, float))]
    win_huginn_bq_vals = [
        float(v)
        for v in (
            _normalize_huginn_summary(r.get("huginn_discovery")).get("attributable_bq_usd")
            for r in operational_runs
        )
        if isinstance(v, (int, float))
    ]

    window_cost = {
        "runs_with_apify_cost": len(apify_vals),
        "runs_with_gemini_cost": len(gem_vals),
        "runs_with_bq_cost": len(bq_vals),
        "total_runs_in_window": len(operational_runs),
        "apify_usd": round(sum(apify_vals), 4) if apify_vals else None,
        "gemini_est_usd": round(sum(gem_vals), 4) if gem_vals else None,
        "bigquery_est_usd": round(sum(bq_vals), 4) if bq_vals else None,
        "huginn_included_bq_usd": round(sum(win_huginn_bq_vals), 6) if win_huginn_bq_vals else None,
        "combined_known_usd": round(sum(apify_vals) + sum(gem_vals) + sum(bq_vals), 4) if (apify_vals or gem_vals or bq_vals) else None,
    }

    mtd_runs = [
        r
        for r in all_normalized
        if r["execution_type"] not in ("dry_run", "preflight_only")
        and (_to_utc_dt(r.get("started_at")) or datetime.min.replace(tzinfo=timezone.utc)).astimezone(SGT).year == now_sgt.year
        and (_to_utc_dt(r.get("started_at")) or datetime.min.replace(tzinfo=timezone.utc)).astimezone(SGT).month == now_sgt.month
    ]
    mtd_apify = [float(r["cost"]["apify_usd"]) for r in mtd_runs if isinstance(r["cost"].get("apify_usd"), (int, float))]
    mtd_gem = [float(r["cost"]["gemini"]["estimated_total_usd"]) for r in mtd_runs if isinstance((r["cost"].get("gemini") or {}).get("estimated_total_usd"), (int, float))]
    mtd_bq = [float(r["cost"]["bigquery"]["estimated_usd"]) for r in mtd_runs if isinstance((r["cost"].get("bigquery") or {}).get("estimated_usd"), (int, float))]
    mtd_cost = {
        "month_label_sgt": now_sgt.strftime("%B %Y"),
        "total_runs": len(mtd_runs),
        "runs_with_apify_cost": len(mtd_apify),
        "runs_with_gemini_cost": len(mtd_gem),
        "runs_with_bq_cost": len(mtd_bq),
        "apify_actual_usd": round(sum(mtd_apify), 4) if mtd_apify else None,
        "gemini_est_usd": round(sum(mtd_gem), 4) if mtd_gem else None,
        "bigquery_est_usd": round(sum(mtd_bq), 4) if mtd_bq else None,
    }

    # Per-source Apify spend across operational runs in window
    apify_by_source: list[dict[str, Any]] = []
    for cfg in EXPECTED_SOURCES:
        pub = cfg["publisher"]
        win_vals = [
            float(s["usage_usd"])
            for r in operational_runs
            for s in [((r.get("sources") or {}).get(pub) or {})]
            if isinstance(s.get("usage_usd"), (int, float))
        ]
        sel_s = ((selected_run.get("sources") or {}).get(pub) or {}) if selected_run else {}
        apify_by_source.append(
            {
                "publisher": pub,
                "is_asiaone": pub == "AsiaOne",
                "source_type": cfg["source_type"],
                "task_ref": cfg["task_ref"],
                "latest_run_usd": sel_s.get("usage_usd"),
                "window_actual_usd": round(sum(win_vals), 6) if win_vals else None,
                "runs_with_cost": len(win_vals),
            }
        )

    apify_by_source.sort(
        key=lambda x: (float(x.get("window_actual_usd") or 0.0), float(x.get("latest_run_usd") or 0.0)),
        reverse=True,
    )

    gcp_billing = {
        "status": "unavailable_configured" if GCP_BILLING_EXPORT_CONFIGURED else "unavailable_no_export",
        "export_configured": GCP_BILLING_EXPORT_CONFIGURED,
        "billing_account_id": GCP_BILLING_ACCOUNT_ID,
        "data_freshness": "Not available (no billing BigQuery export table in asiaone-generative-ai)",
        "message": GCP_BILLING_STATUS_NOTE,
        "setup_required": [
            "In Google Cloud Billing console for account 017F5E-B01248-BB07B5, enable BigQuery export (Standard or Detailed usage cost) into a dataset in project asiaone-generative-ai.",
            "Tag/filter Cloud Run services/jobs (bim-dashboard, bim-weekly-ingestion, bim-industry-classifier), Cloud Workflows, and Vertex AI invoice lines.",
        ],
    }

    missed_rate_data = live_stats.get("huginn_missed_content_rate")
    huginn_summary = _normalize_huginn_summary(
        (selected_run or {}).get("huginn_discovery"),
        missed_content_rate=missed_rate_data,
        execution_type=(selected_run or {}).get("execution_type"),
        latest_huginn_recovery=latest_huginn_ref,
    )

    huginn_bq_sub = huginn_summary.get("attributable_bq_usd")
    bq_note = f"{window_cost['runs_with_bq_cost']}/{window_cost['total_runs_in_window']} runs with BQ scan telemetry (includes Huginn queries when run)."
    if isinstance(win_huginn_bq_vals, list) and win_huginn_bq_vals:
        bq_note = f"{window_cost['runs_with_bq_cost']}/{window_cost['total_runs_in_window']} runs · Huginn scan share: ${sum(win_huginn_bq_vals):.4f}"
    elif isinstance(huginn_bq_sub, (int, float)):
        bq_note = f"{window_cost['runs_with_bq_cost']}/{window_cost['total_runs_in_window']} runs · Selected Huginn share: ${float(huginn_bq_sub):.4f}"

    service_breakdown = [
        {
            "service": "Apify Actors & Scrapers (11 Sources)",
            "basis": "Actual",
            "basis_type": "actual",
            "latest_run_usd": (selected_run["cost"]["apify_usd"] if selected_run else None),
            "window_usd": window_cost["apify_usd"],
            "mtd_usd": mtd_cost["apify_actual_usd"],
            "note": f"{window_cost['runs_with_apify_cost']}/{window_cost['total_runs_in_window']} runs with Apify usage",
        },
        {
            "service": "Vertex AI Gemini + Search Grounding",
            "basis": "Estimated",
            "basis_type": "estimated",
            "latest_run_usd": ((selected_run["cost"]["gemini"] or {}).get("estimated_total_usd") if selected_run else None),
            "window_usd": window_cost["gemini_est_usd"],
            "mtd_usd": mtd_cost["gemini_est_usd"],
            "note": f"{window_cost['runs_with_gemini_cost']}/{window_cost['total_runs_in_window']} runs with AI token telemetry",
        },
        {
            "service": "BigQuery Query Scans (Pipeline + Huginn)",
            "basis": "Estimated",
            "basis_type": "estimated",
            "latest_run_usd": ((selected_run["cost"]["bigquery"] or {}).get("estimated_usd") if selected_run else None),
            "window_usd": window_cost["bigquery_est_usd"],
            "mtd_usd": mtd_cost["bigquery_est_usd"],
            "note": bq_note,
        },
    ]

    pricing_notes = {
        "vertex_pricing_version": VERTEX_PRICING_VERSION,
        "gemini_assumption": f"Vertex AI rate card v{VERTEX_PRICING_VERSION} (accounts for 1,500/day shared free grounding prompts).",
        "bigquery_assumption": "Estimated at $6.25/TiB from job bytes_billed before 1 TiB/month project free tier; Huginn BQ queries are already included in BigQuery Query Scans without double-counting.",
        "gcp_billing_note": GCP_BILLING_STATUS_NOTE,
    }

    # Charts: aggregate Apify actual spend cleanly by execution date (exclude uncosted / non-Apify runs)
    chart_ing_runs = list(reversed((ingestion_runs_in_window or operational_runs)[:12]))
    apify_costed_runs = [r for r in operational_runs if isinstance((r.get("cost") or {}).get("apify_usd"), (int, float))]
    apify_by_date: dict[str, float] = {}
    for r in reversed(apify_costed_runs[:12]):
        dk = (r.get("started_at_sgt") or "")[:10]
        if dk:
            apify_by_date[dk] = round(apify_by_date.get(dk, 0.0) + float(r["cost"]["apify_usd"]), 4)
    apify_trend_chart = {
        "labels": list(apify_by_date.keys()),
        "apify_actual_usd": list(apify_by_date.values()),
    }

    chart_cost_runs = list(reversed(operational_runs[:12]))
    cost_trend_chart = {
        "labels": [r.get("started_at_sgt", "")[:10] for r in chart_cost_runs],
        "run_ids": [r["pipeline_run_id"] for r in chart_cost_runs],
        "apify_actual_usd": [r["cost"]["apify_usd"] for r in chart_cost_runs],
        "gemini_est_usd": [(r["cost"]["gemini"] or {}).get("estimated_total_usd") for r in chart_cost_runs],
        "bigquery_est_usd": [(r["cost"]["bigquery"] or {}).get("estimated_usd") for r in chart_cost_runs],
    }
    volume_vs_review_chart = {
        "labels": [r.get("started_at_sgt", "")[:10] for r in chart_ing_runs],
        "execution_types": [r["execution_type"] for r in chart_ing_runs],
        "eligible_records": [r["total_eligible"] for r in chart_ing_runs],
        "new_records": [r["new_records"] if r["new_records"] is not None else 0 for r in chart_ing_runs],
        "review_flagged": [((r.get("classifier") or {}).get("records") or {}).get("review_flagged") for r in chart_ing_runs],
    }
    source_health_chart = {
        "labels": [s["publisher"] for s in source_rows],
        "latest_records": [int(s["eligible_sponsored"] or 0) for s in source_rows],
        "baseline_median": [s["baseline_median_records"] or 0 for s in source_rows],
        "is_asiaone": [s["is_asiaone"] for s in source_rows],
    }

    # Execution Grid + History rows (all runs in window, including scheduled, backfill, and standalone classifier runs)
    history_rows = []
    for r in runs_in_window[:30]:
        r_assoc_clf = _find_associated_classifier_run(r, all_normalized)
        r_stages = _build_stages_for_run(
            r,
            live_stats,
            now_utc=now,
            is_latest=False,
            separate_clf_run=r_assoc_clf,
            historical_mode=True,
        )
        if r.get("classifier"):
            r_clf = _enrich_classifier_summary(
                r.get("classifier"),
                source_run_id=r.get("pipeline_run_id"),
                attribution="attached_to_run",
            )
        elif r_assoc_clf and r_assoc_clf.get("classifier"):
            r_clf = _enrich_classifier_summary(
                r_assoc_clf.get("classifier"),
                source_run_id=r_assoc_clf.get("pipeline_run_id"),
                attribution="separate_manual_run",
            )
        else:
            r_clf = _enrich_classifier_summary(None, source_run_id=r.get("pipeline_run_id"), attribution="unavailable")
        r_compact_win = _format_compact_window_sgt(r.get("window_start_utc"), r.get("window_end_utc"), r.get("execution_type"))
        r_dropdown_label = _format_execution_dropdown_label(r)
        r_show_in_selector = r["execution_type"] in ("scheduled", "manual_backfill", "huginn_backfill_recovery")
        history_rows.append(
            {
                "pipeline_run_id": r["pipeline_run_id"],
                "mode": r.get("mode"),
                "execution_type": r["execution_type"],
                "execution_label": EXECUTION_TYPE_LABELS.get(r["execution_type"], r["execution_type"]),
                "dropdown_label": r_dropdown_label,
                "compact_window_label": r_compact_win,
                "show_in_selector": r_show_in_selector,
                "workflow_execution_id": r["workflow_execution_id"],
                "status": r["status"],
                "started_at_sgt": r["started_at_sgt"],
                "completed_at_sgt": r["completed_at_sgt"],
                "started_at_utc_iso": r.get("started_at_utc_iso"),
                "completed_at_utc_iso": r.get("completed_at_utc_iso"),
                "duration_s": r["duration_s"],
                "window_sgt": f"{fmt_sgt_date(r.get('window_start_utc')) or '-'} -> {fmt_sgt_date(r.get('window_end_utc')) or '-'}",
                "succeeded_sources_count": None if r["execution_type"] in NON_SCRAPER_EXECUTION_TYPES else r["succeeded_sources_count"],
                "total_eligible": None if r["execution_type"] in NON_SCRAPER_EXECUTION_TYPES else r["total_eligible"],
                "new_records": (r.get("huginn_discovery") or {}).get("added") if r["execution_type"] == "huginn_backfill_recovery" else r["new_records"],
                "updated_records": r["updated_records"],
                "apify_usd": r["cost"]["apify_usd"],
                "apify_basis": r["cost"]["apify_basis"],
                "gemini_est_usd": (r["cost"]["gemini"] or {}).get("estimated_total_usd"),
                "bq_est_usd": (r["cost"]["bigquery"] or {}).get("estimated_usd"),
                "error_message": r["error_message"],
                "has_v25_telemetry": r["has_v25_telemetry"],
                "logs_applicable": bool(
                    r.get("workflow_execution_id")
                    or r["execution_type"] in ("scheduled", "manual_classifier", "preflight_only")
                    or str(r.get("pipeline_run_id") or "").startswith("clf_")
                ),
                "huginn_discovery": _normalize_huginn_summary(
                    r.get("huginn_discovery"),
                    missed_content_rate=missed_rate_data if r["execution_type"] == "huginn_backfill_recovery" else None,
                    execution_type=r["execution_type"],
                    latest_huginn_recovery=latest_huginn_ref,
                ),
                "stages": r_stages,
                "sources": _build_source_rows_for_run(r, baselines),
                "classifier": r_clf,
            }
        )

    actionable_issues = [i for i in issues if i.get("actionable", True)]
    if any(i["severity"] == "critical" for i in actionable_issues):
        overall_health = "Critical"
    elif any(i["severity"] == "warning" for i in actionable_issues):
        overall_health = "Degraded"
    elif latest_run and latest_run["status"] == "SUCCESS":
        overall_health = "Healthy"
    else:
        overall_health = "Unknown"

    selected_problem_stage = next((s["stage_id"] for s in stages if s["status"] in ("FAIL", "WARN", "BLOCKED")), None)
    _sel_etype = (selected_run or {}).get("execution_type")
    _default_fallback = (
        "classifier"
        if _sel_etype == "manual_classifier"
        else ("huginn_discovery" if _sel_etype == "huginn_backfill_recovery" else "source_scrapers")
    )
    default_focus_stage_id = (
        actionable_issues[0]["stage_id"]
        if (actionable_issues and not (_sel_etype in NON_SCRAPER_EXECUTION_TYPES))
        else (selected_problem_stage or _default_fallback)
    )

    review_quality = _build_review_quality_summary(selected_clf if selected_clf.get("available") else None, live_stats)
    oldest_pending_dt = _to_utc_dt(live_stats.get("oldest_pending_review_at"))
    oldest_pending_days = round(max(0.0, (now - oldest_pending_dt).total_seconds() / 86400.0), 1) if oldest_pending_dt else None
    sel_window_sgt = (
        f"{fmt_sgt_date(selected_run.get('window_start_utc')) or '-'} -> {fmt_sgt_date(selected_run.get('window_end_utc')) or '-'}"
        if selected_run
        else None
    )

    return {
        "generated_at_sgt": fmt_sgt(now),
        "pricing_version": VERTEX_PRICING_VERSION,
        "execution_type_labels": dict(EXECUTION_TYPE_LABELS),
        "stage_defs": list(MONITOR_STAGE_DEFS),
        "overview": {
            "overall_health": overall_health,
            "latest_run_id": latest_run["pipeline_run_id"] if latest_run else None,
            "selected_run_id": selected_run["pipeline_run_id"] if selected_run else None,
            "latest_run_status": latest_run["status"] if latest_run else None,
            "latest_run_type": latest_run["execution_type"] if latest_run else None,
            "latest_run_started_sgt": latest_run["started_at_sgt"] if latest_run else None,
            "latest_run_duration_s": latest_run["duration_s"] if latest_run else None,
            "selected_run_status": selected_run["status"] if selected_run else None,
            "selected_run_type": selected_run["execution_type"] if selected_run else None,
            "selected_run_label": EXECUTION_TYPE_LABELS.get((selected_run or {}).get("execution_type", "unknown"), "Unknown"),
            "selected_execution_summary": _format_execution_dropdown_label(selected_run) if selected_run else None,
            "selected_run_window_compact": _format_compact_window_sgt(
                selected_run.get("window_start_utc"), selected_run.get("window_end_utc"), selected_run.get("execution_type")
            ) if selected_run else None,
            "selected_run_started_sgt": selected_run["started_at_sgt"] if selected_run else None,
            "selected_run_window_sgt": sel_window_sgt,
            "selected_run_duration_s": selected_run["duration_s"] if selected_run else None,
            "latest_huginn_recovery_run": latest_huginn_ref,
            "latest_classifier_run_id": latest_clf_run["pipeline_run_id"] if latest_clf_run else None,
            "latest_classifier_sgt": latest_clf_run["started_at_sgt"] if latest_clf_run else None,
            "latest_classifier_status": latest_clf_run["status"] if latest_clf_run else None,
            "latest_classifier_started_utc_iso": latest_clf_run.get("started_at_utc_iso") if latest_clf_run else None,
            "latest_classifier_completed_utc_iso": latest_clf_run.get("completed_at_utc_iso") if latest_clf_run else None,
            "sources_succeeded": None if _sel_etype in NON_SCRAPER_EXECUTION_TYPES else (selected_run["succeeded_sources_count"] if selected_run else 0),
            "sources_total": len(EXPECTED_SOURCES),
            "new_records_latest": (
                (selected_run.get("huginn_discovery") or {}).get("added")
                if _sel_etype == "huginn_backfill_recovery"
                else (selected_run["new_records"] if selected_run else None)
            ),
            "updated_records_latest": selected_run["updated_records"] if selected_run else None,
            "eligible_records_latest": None if _sel_etype in NON_SCRAPER_EXECUTION_TYPES else (selected_run["total_eligible"] if selected_run else 0),
            "pending_review_count": int(live_stats.get("pending_review_count") or 0),
            "completed_review_count": int(live_stats.get("completed_review_count") or 0),
            "oldest_pending_review_sgt": fmt_sgt(live_stats.get("oldest_pending_review_at")),
            "oldest_pending_age_days": oldest_pending_days,
            "latest_retained_published_sgt": fmt_sgt(live_stats.get("latest_retained_published_at")),
            "total_retained_records": int(live_stats.get("total_retained_records") or 0),
            "dictionary_count": int(live_stats.get("dictionary_count") or 0),
            "latest_run_cost": selected_run["cost"] if selected_run else None,
            "window_cost": window_cost,
            "mtd_cost": mtd_cost,
            "schedule": schedule_status,
            "issue_count": len(issues),
            "actionable_issue_count": len(actionable_issues),
            "default_focus_stage_id": default_focus_stage_id,
        },
        "costs": {
            "latest_run": selected_run["cost"] if selected_run else None,
            "window": window_cost,
            "mtd": mtd_cost,
            "by_source": apify_by_source,
            "service_breakdown": service_breakdown,
            "gcp_billing": gcp_billing,
            "pricing_notes": pricing_notes,
        },
        "issues": issues,
        "stages": stages,
        "sources": source_rows,
        "classifier": selected_clf,
        "review_quality": review_quality,
        "huginn_discovery": huginn_summary,
        "runs": history_rows,
        "charts": {
            "apify_trend": apify_trend_chart,
            "cost_trend": cost_trend_chart,
            "volume_vs_review": volume_vs_review_chart,
            "source_health": source_health_chart,
        },
    }


_HUGINN_RATE_CACHE: TTLCache = TTLCache(maxsize=4, ttl=300)


def _fetch_huginn_missed_content_rate(client: bigquery.Client) -> dict[str, Any]:
    """Compute Observed Apify Missed-Content Rate strictly over comparable publisher & Huginn date coverage."""
    if "rate" in _HUGINN_RATE_CACHE:
        return _HUGINN_RATE_CACHE["rate"]

    sql = f"""
    WITH h_pubs AS (
      SELECT
        CASE
          WHEN LOWER(publisher) IN ('asiaone', 'asiaone.com') THEN 'AsiaOne'
          WHEN LOWER(publisher) IN ('straitstimes', 'the straits times', 'st', 'straitstimes.com') THEN 'The Straits Times'
          WHEN LOWER(publisher) IN ('cna', 'channelnewsasia', 'cna luxury', 'cnaluxury') THEN 'CNA'
          WHEN LOWER(publisher) IN ('mothership', 'mothership.sg') THEN 'Mothership'
          WHEN LOWER(publisher) IN ('mustsharenews', 'mustsharenews.com') THEN 'MustShareNews'
          WHEN LOWER(publisher) IN ('businesstimes', 'the business times', 'bt') THEN 'The Business Times'
          WHEN LOWER(publisher) IN ('vulcanpost', 'vulcan post') THEN 'Vulcan Post'
          WHEN LOWER(publisher) IN ('ricemedia', 'rice media') THEN 'RICE Media'
          WHEN LOWER(publisher) IN ('8days', '8 days') THEN '8days'
          ELSE NULL
        END AS canon_pub,
        MIN(published_at) AS h_min,
        MAX(published_at) AS h_max,
        COUNT(*) AS h_rows
      FROM `{PROJECT_ID}.huginn_social_monitoring.mastertable_articles`
      WHERE published_at >= TIMESTAMP('2025-12-31 16:00:00+00')
      GROUP BY 1
      HAVING canon_pub IS NOT NULL
    ),
    s_live AS (
      SELECT
        s.record_id,
        s.publisher,
        LOWER(REGEXP_REPLACE(SPLIT(SPLIT(COALESCE(s.content_url, ''), '?')[SAFE_OFFSET(0)], '#')[SAFE_OFFSET(0)], r'^(https?://)?(www\\.|m\\.)?|/$', '')) AS norm_url,
        s.published_at,
        (
          s.scraped_at >= TIMESTAMP('2026-11-16 16:20:00+00')
          AND s.scraped_at <= TIMESTAMP('2026-11-16 17:00:00+00')
        ) AS is_huginn_batch
      FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
      WHERE s.published_at >= TIMESTAMP('2025-12-31 16:00:00+00')
        AND ('website' IN UNNEST(s.source_platform))
        AND s.deleted_at IS NULL
    )
    SELECT
      hp.canon_pub AS publisher,
      hp.h_rows,
      FORMAT_TIMESTAMP('%Y-%m-%d', hp.h_min, 'Asia/Singapore') AS coverage_start_sgt,
      FORMAT_TIMESTAMP('%Y-%m-%d', hp.h_max, 'Asia/Singapore') AS coverage_end_sgt,
      COUNT(DISTINCT IF(s.published_at BETWEEN hp.h_min AND hp.h_max, s.norm_url, NULL)) AS comparable_total_articles,
      COUNT(DISTINCT IF(NOT s.is_huginn_batch AND s.published_at BETWEEN hp.h_min AND hp.h_max, s.norm_url, NULL)) AS comparable_apify_articles,
      COUNT(DISTINCT IF(s.is_huginn_batch AND s.published_at BETWEEN hp.h_min AND hp.h_max, s.norm_url, NULL)) AS comparable_huginn_only_articles
    FROM h_pubs hp
    LEFT JOIN s_live s ON s.publisher = hp.canon_pub
    GROUP BY 1, 2, 3, 4
    ORDER BY comparable_total_articles DESC, publisher ASC
    """
    try:
        rows = [dict(r) for r in client.query(sql).result()]
        covered_pubs = set()
        by_pub: list[dict[str, Any]] = []
        tot_all = 0
        apify_all = 0
        huginn_all = 0
        for row in rows:
            pub = str(row.get("publisher") or "")
            covered_pubs.add(pub)
            tot = int(row.get("comparable_total_articles") or 0)
            apf = int(row.get("comparable_apify_articles") or 0)
            hug = int(row.get("comparable_huginn_only_articles") or 0)
            tot_all += tot
            apify_all += apf
            huginn_all += hug
            by_pub.append(
                {
                    "publisher": pub,
                    "huginn_articles": int(row.get("h_rows") or 0),
                    "coverage_start_sgt": row.get("coverage_start_sgt"),
                    "coverage_end_sgt": row.get("coverage_end_sgt"),
                    "comparable_total_articles": tot,
                    "comparable_apify_articles": apf,
                    "comparable_huginn_only_articles": hug,
                    "missed_rate_pct": round((hug / tot) * 100.0, 2) if tot > 0 else None,
                }
            )
        all_web_pubs = [c["publisher"] for c in EXPECTED_SOURCES if c["source_type"] == "website"]
        excluded_pubs = [p for p in all_web_pubs if p not in covered_pubs]
        payload = {
            "available": bool(by_pub),
            "definition": "verified Huginn-only sponsored articles / distinct confirmed sponsored articles from Apify or Huginn within each publisher's overlapping Huginn coverage dates",
            "comparable_publishers_count": len(by_pub),
            "comparable_total_articles": tot_all if tot_all > 0 else None,
            "comparable_apify_articles": apify_all if tot_all > 0 else None,
            "comparable_huginn_only_articles": huginn_all if tot_all > 0 else None,
            "missed_rate_pct": round((huginn_all / tot_all) * 100.0, 2) if tot_all > 0 else None,
            "by_publisher": by_pub,
            "excluded_no_huginn_coverage": excluded_pubs,
        }
        _HUGINN_RATE_CACHE["rate"] = payload
        return payload
    except Exception as exc:
        logger.warning("Could not compute Huginn comparable missed-content rate: %s", _sanitize_log_text(exc))
        return {
            "available": False,
            "definition": "Comparable Huginn coverage rate unavailable.",
            "missed_rate_pct": None,
            "by_publisher": [],
            "excluded_no_huginn_coverage": [],
        }


def fetch_monitor_overview(
    bq_client: Any,
    days: int = 60,
    include_backfill: bool = True,
    selected_run_id: str | None = None,
) -> dict[str, Any]:
    """Fetch read-only BIM pipeline telemetry and dataset summary from BigQuery (short TTL cached)."""
    cache_key = f"overview:{days}:{include_backfill}:{selected_run_id or 'latest'}"
    if cache_key in _MONITOR_CACHE:
        return _MONITOR_CACHE[cache_key]

    client: bigquery.Client = bq_client.client if hasattr(bq_client, "client") else bq_client
    client_us: bigquery.Client = getattr(bq_client, "client_us", None)
    if client_us is None:
        try:
            client_us = bigquery.Client(
                project=PROJECT_ID,
                credentials=getattr(client, "_credentials", None),
                location="US",
            )
        except Exception:
            client_us = client

    runs_sql = f"""
    SELECT
      pipeline_run_id,
      mode,
      status,
      started_at,
      completed_at,
      window_start,
      window_end,
      error_message,
      execution_type,
      workflow_execution_id,
      TO_JSON_STRING(website_stats_json) AS website_stats_json,
      TO_JSON_STRING(meta_stats_json) AS meta_stats_json,
      TO_JSON_STRING(telegram_stats_json) AS telegram_stats_json,
      TO_JSON_STRING(apify_runs_json) AS apify_runs_json,
      TO_JSON_STRING(telemetry_json) AS telemetry_json
    FROM `{PROJECT_ID}.{DATASET_ID}.ingestion_runs`
    ORDER BY started_at DESC
    LIMIT 60
    """
    try:
        raw_runs = [dict(row) for row in client.query(runs_sql).result()]
    except Exception:
        legacy_sql = runs_sql.replace(f"`{PROJECT_ID}.{DATASET_ID}.ingestion_runs`", f"`{PROJECT_ID}.raw_ingestion.ingestion_runs`")
        try:
            raw_runs = [dict(row) for row in client_us.query(legacy_sql).result()]
        except Exception:
            raw_runs = []

    live_sql = f"""
    SELECT
      (SELECT COUNT(*)
       FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
       WHERE s.published_at >= TIMESTAMP('2025-12-31 16:00:00+00')
         AND s.deleted_at IS NULL
      ) AS total_retained_records,
      (SELECT MAX(s.published_at)
       FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
       WHERE s.published_at >= TIMESTAMP('2025-12-31 16:00:00+00')
         AND s.deleted_at IS NULL
      ) AS latest_retained_published_at,
      (SELECT COUNT(*)
       FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
       WHERE s.review_status = 'Pending'
         AND s.deleted_at IS NULL
      ) AS pending_review_count,
      (SELECT COUNT(*)
       FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
       WHERE s.review_status = 'Completed'
         AND s.deleted_at IS NULL
      ) AS completed_review_count,
      (SELECT MIN(s.published_at)
       FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
       WHERE s.review_status = 'Pending'
         AND s.deleted_at IS NULL
      ) AS oldest_pending_review_at,
      (SELECT COUNT(*) FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`) AS dictionary_count
    """
    live_rows = list(client.query(live_sql).result())
    live_stats = dict(live_rows[0]) if live_rows else {}

    # Live latest weekly cohort classification + review reason & extraction-failure breakdown
    cohort_sql = f"""
    WITH max_week AS (
      SELECT DATE_TRUNC(MAX(DATE(s.published_at, 'Asia/Singapore')), WEEK(MONDAY)) AS wk_start
      FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
      WHERE s.published_at >= TIMESTAMP('2025-12-31 16:00:00+00')
        AND s.deleted_at IS NULL
    )
    SELECT
      s.record_id,
      s.publisher,
      s.source_platform,
      ARRAY_LENGTH(IFNULL(s.sponsors_raw, CAST([] AS ARRAY<STRING>))) AS raw_len,
      io.review_flag,
      io.method,
      CAST(mw.wk_start AS STRING) AS wk_start
    FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
    CROSS JOIN max_week mw
    LEFT JOIN `{PROJECT_ID}.{DATASET_ID}.industry_output` io ON s.record_id = io.record_id
    WHERE DATE_TRUNC(DATE(s.published_at, 'Asia/Singapore'), WEEK(MONDAY)) = mw.wk_start
      AND s.deleted_at IS NULL
    """
    try:
        cohort_rows = [dict(r) for r in client.query(cohort_sql).result()]
        if cohort_rows:
            wk_label = str(cohort_rows[0].get("wk_start") or "Latest Week")
            reason_cnts = {k: 0 for k in REVIEW_REASON_LABELS}
            pub_buckets: dict[str, dict[str, Any]] = {}
            seen_rec: set[str] = set()
            total_out = 0
            no_rev_out = 0
            rev_out = 0
            for cr in cohort_rows:
                rid = str(cr.get("record_id") or "")
                pub = str(cr.get("publisher") or "Unknown")
                raw_len = int(cr.get("raw_len") or 0)
                rflag = str(cr.get("review_flag") or "")
                method = str(cr.get("method") or "")
                pb = pub_buckets.setdefault(
                    pub,
                    {
                        "publisher": pub,
                        "is_asiaone": pub == "AsiaOne",
                        "records": 0,
                        "output_rows": 0,
                        "review_flagged": 0,
                        "missing_original_sponsors": 0,
                    },
                )
                if rid and rid not in seen_rec:
                    seen_rec.add(rid)
                    pb["records"] += 1
                    if raw_len == 0:
                        pb["missing_original_sponsors"] += 1
                if rflag:
                    total_out += 1
                    pb["output_rows"] += 1
                    if rflag == "No Review":
                        no_rev_out += 1
                    else:
                        rev_out += 1
                        pb["review_flagged"] += 1
                        if "Error Fallback" in method or "(No AI)" in method:
                            reason_cnts["gemini_or_grounding_failure"] += 1
                        elif method.startswith("Missing Disclosure"):
                            if "Insufficient Evidence" in method or "Non-Sponsored" in method:
                                reason_cnts["missing_sponsorship_evidence"] += 1
                            else:
                                reason_cnts["missing_original_sponsor"] += 1
                        elif "New Entity" in method or "Recovered Sponsor Unmatched" in method:
                            reason_cnts["genuine_new_sponsor"] += 1
                        elif "Quarantined" in method or "Tier 1:" in method:
                            reason_cnts["ambiguous_identity"] += 1
                        elif raw_len == 0:
                            reason_cnts["missing_original_sponsor"] += 1
                        else:
                            reason_cnts["existing_matching_difficulty"] += 1

            pub_list = []
            for p_val in pub_buckets.values():
                rec_n = p_val["records"]
                out_n = p_val["output_rows"] or rec_n
                p_val["review_rate_pct"] = round((p_val["review_flagged"] / out_n) * 100.0, 1) if out_n > 0 else 0.0
                p_val["extraction_failure_rate_pct"] = round((p_val["missing_original_sponsors"] / rec_n) * 100.0, 1) if rec_n > 0 else 0.0
                pub_list.append(p_val)

            live_stats["live_latest_totals"] = {
                "cohort_label": f"Week of {wk_label} (SGT)",
                "unique_records": len(seen_rec),
                "output_rows": total_out,
                "no_review_rows": no_rev_out,
                "review_rows": rev_out,
            }
            live_stats["live_review_reasons"] = reason_cnts
            live_stats["live_publisher_quality"] = pub_list
    except Exception as exc:
        logger.warning("Could not query live cohort review quality metrics: %s", exc)

    live_stats["huginn_missed_content_rate"] = _fetch_huginn_missed_content_rate(client)

    result = compute_monitor_overview_from_data(
        raw_runs=raw_runs,
        live_stats=live_stats,
        days=days,
        include_backfill=include_backfill,
        selected_run_id=selected_run_id,
    )
    _MONITOR_CACHE[cache_key] = result
    return result


def _build_cloud_logging_filter(
    *,
    run_id: str | None = None,
    stage: str | None = None,
    severity: str = "ALL",
    workflow_execution_id: str | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
) -> tuple[str, str, str]:
    """Return (filter_expr, resource_label, console_url)."""
    st = (stage or "all").strip().lower()
    rid = (run_id or "").strip()
    if st in ("execution", "all") and rid:
        if rid.startswith("clf_"):
            st = "classifier"
        elif rid.startswith("run_"):
            st = "source_scrapers"

    if st == "trigger":
        res_clause = 'resource.type="workflows.googleapis.com/Workflow" AND resource.labels.workflow_id="bim-weekly-orchestration"'
        if workflow_execution_id:
            clean_wf = re.sub(r"[^A-Za-z0-9_-]", "", workflow_execution_id)
            if clean_wf:
                res_clause += f' AND labels.execution_id="{clean_wf}"'
        res_label = "Cloud Workflows · bim-weekly-orchestration"
        console_url = f"https://console.cloud.google.com/workflows/workflow/{REGION}/bim-weekly-orchestration/executions?project={PROJECT_ID}"
    elif st in ("apify_preflight", "source_scrapers", "bigquery_ingestion"):
        res_clause = 'resource.type="cloud_run_job" AND resource.labels.job_name="bim-weekly-ingestion" AND NOT logName:"cloudaudit.googleapis.com"'
        res_label = "Cloud Run Job · bim-weekly-ingestion"
        console_url = f"https://console.cloud.google.com/run/jobs/details/{REGION}/bim-weekly-ingestion/logs?project={PROJECT_ID}"
    elif st in ("classifier", "review_routing"):
        res_clause = 'resource.type="cloud_run_job" AND resource.labels.job_name="bim-industry-classifier" AND NOT logName:"cloudaudit.googleapis.com"'
        res_label = "Cloud Run Job · bim-industry-classifier"
        console_url = f"https://console.cloud.google.com/run/jobs/details/{REGION}/bim-industry-classifier/logs?project={PROJECT_ID}"
    elif st == "dashboard_availability":
        res_clause = 'resource.type="cloud_run_revision" AND resource.labels.service_name="bim-dashboard" AND NOT logName:"cloudaudit.googleapis.com"'
        res_label = "Cloud Run Service · bim-dashboard"
        console_url = f"https://console.cloud.google.com/run/detail/{REGION}/bim-dashboard/logs?project={PROJECT_ID}"
    else:
        res_clause = (
            '(resource.labels.job_name="bim-weekly-ingestion" '
            'OR resource.labels.job_name="bim-industry-classifier" '
            'OR resource.labels.service_name="bim-dashboard" '
            'OR resource.labels.workflow_id="bim-weekly-orchestration") '
            'AND NOT logName:"cloudaudit.googleapis.com"'
        )
        res_label = "All BIM Pipeline Cloud Resources"
        console_url = f"https://console.cloud.google.com/logs/query?project={PROJECT_ID}"

    parts = [f"({res_clause})"]

    start_dt = _to_utc_dt(started_at)
    end_dt = _to_utc_dt(completed_at)
    now = datetime.now(timezone.utc)
    if start_dt:
        t_min = (start_dt - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        t_max = ((end_dt or (start_dt + timedelta(minutes=30))) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        parts.append(f'timestamp>="{t_min}" AND timestamp<="{t_max}"')
    else:
        t_min = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        parts.append(f'timestamp>="{t_min}"')

    sev_up = (severity or "ALL").strip().upper()
    if sev_up in ("WARNING", "ERROR", "CRITICAL"):
        parts.append(f"severity>={sev_up}")

    return " AND ".join(parts), res_label, console_url


def fetch_pipeline_logs(
    *,
    run_id: str | None = None,
    stage: str | None = None,
    severity: str = "ALL",
    workflow_execution_id: str | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
    limit: int = 80,
) -> dict[str, Any]:
    """Lazy-load sanitized Cloud Logging entries scoped to BIM jobs, workflows, and dashboard."""
    bounded_limit = max(10, min(int(limit or 80), 200))
    cache_key = f"logs:{run_id or ''}:{stage or 'all'}:{severity}:{workflow_execution_id or ''}:{started_at or ''}:{completed_at or ''}:{bounded_limit}"
    if cache_key in _LOG_CACHE:
        cached = dict(_LOG_CACHE[cache_key])
        cached["cached"] = True
        return cached

    filter_expr, res_label, console_url = _build_cloud_logging_filter(
        run_id=run_id,
        stage=stage,
        severity=severity,
        workflow_execution_id=workflow_execution_id,
        started_at=started_at,
        completed_at=completed_at,
    )

    st_norm = (stage or "all").strip().lower()
    if st_norm == "trigger":
        log_scope, scope_label = "workflow", "Workflow-level logs"
    elif st_norm in ("execution", "all"):
        log_scope, scope_label = "execution", "Execution-level logs"
    else:
        log_scope, scope_label = "task", "Task-specific logs"

    try:
        from google.auth import default as google_auth_default
        from google.auth.transport.requests import AuthorizedSession

        creds, _ = google_auth_default(scopes=["https://www.googleapis.com/auth/logging.read"])
        authed_session = AuthorizedSession(creds)
        resp = authed_session.post(
            "https://logging.googleapis.com/v2/entries:list",
            json={
                "resourceNames": [f"projects/{PROJECT_ID}"],
                "filter": filter_expr,
                "orderBy": "timestamp desc",
                "pageSize": bounded_limit,
            },
            timeout=10,
        )
        if resp.status_code != 200:
            payload = {
                "available": False,
                "cached": False,
                "log_scope": log_scope,
                "scope_label": scope_label,
                "resource_summary": res_label,
                "console_url": console_url,
                "filter_used": filter_expr,
                "note": f"Cloud Logging returned HTTP {resp.status_code}; use Cloud Console link to inspect full logs.",
                "entries": [],
            }
            return payload

        raw_entries = (resp.json() or {}).get("entries") or []
    except Exception as exc:
        logger.warning("Cloud Logging query failed: %s", _sanitize_log_text(exc))
        return {
            "available": False,
            "cached": False,
            "log_scope": log_scope,
            "scope_label": scope_label,
            "resource_summary": res_label,
            "console_url": console_url,
            "filter_used": filter_expr,
            "note": "Live Cloud Logging query is unavailable in this environment; open Cloud Console logs directly.",
            "entries": [],
        }

    formatted: list[dict[str, Any]] = []
    for entry in raw_entries:
        ts_raw = entry.get("timestamp")
        sev = str(entry.get("severity") or "DEFAULT").upper()
        text_msg = entry.get("textPayload")
        structured_obj: Any = None
        if isinstance(entry.get("jsonPayload"), dict):
            jp = entry["jsonPayload"]
            structured_obj = jp
            primary = jp.get("message") or jp.get("msg") or jp.get("event") or jp.get("step") or jp.get("status")
            meta_bits = []
            for k in ("stage", "publisher", "source", "status", "run_id", "processed", "routed", "error"):
                if k in jp and jp[k] not in (None, ""):
                    meta_bits.append(f"{k}={jp[k]}")
            if text_msg is None:
                if primary and meta_bits:
                    text_msg = f"{primary} ({', '.join(meta_bits[:5])})"
                elif primary:
                    text_msg = str(primary)
                elif meta_bits:
                    text_msg = ", ".join(meta_bits)
                else:
                    text_msg = json.dumps(jp, ensure_ascii=False)
        elif isinstance(entry.get("protoPayload"), dict):
            pp = entry["protoPayload"]
            structured_obj = pp
            if text_msg is None:
                method = pp.get("methodName") or pp.get("serviceName") or "audit"
                st_msg = (pp.get("status") or {}).get("message") if isinstance(pp.get("status"), dict) else None
                res_name = pp.get("resourceName") or ""
                text_msg = f"{method}: {st_msg or res_name}".strip(": ")
        elif isinstance(entry.get("httpRequest"), dict):
            hr = entry["httpRequest"]
            structured_obj = hr
            if text_msg is None:
                text_msg = f"{hr.get('requestMethod', 'GET')} {hr.get('requestUrl', '')} -> {hr.get('status', '')}"
        elif isinstance(text_msg, str) and "{" in text_msg and "}" in text_msg:
            brace_idx = text_msg.find("{")
            candidate = text_msg[brace_idx:].strip()
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    structured_obj = parsed
                    prefix = text_msg[:brace_idx].strip(" :-")
                    kvs = [f"{k}={v}" for k, v in list(parsed.items())[:5]]
                    text_msg = f"{prefix}: {', '.join(kvs)}" if prefix else ", ".join(kvs)
            except Exception:
                pass

        clean_msg = _sanitize_log_text(text_msg or "(structured entry)")
        first_line, sep, rest = clean_msg.partition("\n")
        raw_payload = (
            _sanitize_log_text(json.dumps(structured_obj, indent=2, ensure_ascii=False))[:4000]
            if structured_obj is not None
            else None
        )
        res_labels = (entry.get("resource") or {}).get("labels") or {}
        source_name = res_labels.get("job_name") or res_labels.get("service_name") or res_labels.get("workflow_id") or "gcp"
        formatted.append(
            {
                "timestamp_sgt": fmt_sgt(ts_raw) or str(ts_raw or ""),
                "timestamp_utc": str(ts_raw or ""),
                "severity": sev,
                "source": source_name,
                "message": first_line[:600],
                "stack_trace": (rest[:2500] if sep and rest.strip() else None),
                "raw_payload": raw_payload,
            }
        )

    payload = {
        "available": True,
        "cached": False,
        "log_scope": log_scope,
        "scope_label": scope_label,
        "resource_summary": res_label,
        "console_url": console_url,
        "filter_used": filter_expr,
        "entry_count": len(formatted),
        "note": None,
        "entries": formatted,
    }
    _LOG_CACHE[cache_key] = payload
    return payload
