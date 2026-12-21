"""CLI Entrypoint for BIM Sponsored-Content Ingestion Pipeline (Website + Meta + Telegram)."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import uuid
from datetime import date, datetime, timezone
from typing import Any

from apify_client import ApifyAuthError, ApifyClient, ApifyUsageLimitError
from bigquery_client import BQClient
from config import (
    DEFAULT_DATASET_ID,
    DEFAULT_META_TABLE,
    DEFAULT_PROJECT_ID,
    DEFAULT_SPONSORS_TABLE,
    META_TASK_ID,
    SGT_TZ,
    TELEGRAM_TASK_ID,
    WEBSITE_TASKS,
)
from date_windows import (
    get_meta_refresh_datetime_window,
    get_weekly_datetime_window,
)
from huginn_discovery import (
    DEFAULT_HUGINN_LOOKBACK_DAYS,
    DEFAULT_HUGINN_TABLE,
    run_huginn_discovery,
)
from ingestion_stats import (
    SPONSORS_BUSINESS_FIELDS,
    classify_meta_records,
    classify_records,
    format_ingestion_summary_report,
)
from meta_pipeline import run_meta_pipeline
from telegram_pipeline import run_telegram_pipeline
from website_pipeline import run_website_pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run BIM Sponsored-Content Apify to BigQuery Ingestion Pipeline."
    )
    parser.add_argument(
        "--mode",
        choices=["weekly", "dry-run"],
        default=os.environ.get("PIPELINE_MODE", "weekly"),
        help="Pipeline execution mode (default: weekly)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.environ.get("DRY_RUN", "false").lower() in ("true", "1", "yes"),
        help="Run pipeline transformations and statistics without modifying BigQuery",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        default=os.environ.get("PREFLIGHT_ONLY", "false").lower() in ("true", "1", "yes"),
        help="Verify Apify authentication, task read access, and BigQuery access without running paid actors",
    )
    parser.add_argument(
        "--exec-date",
        default=os.environ.get("EXEC_DATE"),
        help="Execution date override (YYYY-MM-DD) in Asia/Singapore timezone",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=int(os.environ.get("MAX_APIFY_CONCURRENCY", "3")),
        help="Maximum concurrent website scraper tasks (default: 3)",
    )
    parser.add_argument(
        "--project",
        default=os.environ.get("GCP_PROJECT", DEFAULT_PROJECT_ID),
        help="GCP Project ID for BigQuery",
    )
    parser.add_argument(
        "--dataset",
        default=os.environ.get("BQ_DATASET", DEFAULT_DATASET_ID),
        help="BigQuery Dataset ID",
    )
    parser.add_argument(
        "--pipeline-run-id",
        default=os.environ.get("PIPELINE_RUN_ID"),
        help="Optional explicit pipeline_run_id override for correlation",
    )
    parser.add_argument(
        "--workflow-execution-id",
        default=os.environ.get("WORKFLOW_EXECUTION_ID"),
        help="Optional Cloud Workflows execution ID for correlation",
    )
    parser.add_argument(
        "--execution-type",
        default=os.environ.get("EXECUTION_TYPE"),
        help="Execution classification (scheduled, manual_backfill, retry, preflight_only, dry_run, verification)",
    )
    parser.add_argument(
        "--disable-huginn-discovery",
        action="store_true",
        default=os.environ.get("BIM_ENABLE_HUGINN_DISCOVERY", "true").lower() in ("false", "0", "no"),
        help="Skip supplementary Huginn BigQuery sponsored-content discovery",
    )
    parser.add_argument(
        "--force-huginn-discovery",
        action="store_true",
        default=os.environ.get("BIM_FORCE_HUGINN_DISCOVERY", "false").lower() in ("true", "1", "yes"),
        help="Explicitly enable Huginn discovery on an ad-hoc manual/recovery run",
    )
    parser.add_argument(
        "--huginn-lookback-days",
        type=int,
        default=DEFAULT_HUGINN_LOOKBACK_DAYS,
        help=f"Extra lookback days prior to window_start for Huginn BigQuery discovery (default: {DEFAULT_HUGINN_LOOKBACK_DAYS})",
    )
    parser.add_argument(
        "--huginn-table",
        default=DEFAULT_HUGINN_TABLE,
        help=f"Huginn BigQuery source table or view (default: {DEFAULT_HUGINN_TABLE})",
    )
    return parser.parse_args()


def to_utc_timestamp_str(dt: datetime) -> str:
    """Convert SGT or naive datetime to UTC ISO-8601 string for BigQuery TIMESTAMP."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SGT_TZ)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def all_configured_task_ids() -> list[str]:
    return [*WEBSITE_TASKS.values(), META_TASK_ID, TELEGRAM_TASK_ID]


def evaluate_collection_failures(
    website_stats: dict[str, Any],
    meta_error: str | None,
    telegram_error: str | None,
) -> tuple[list[str], int]:
    """Identify per-source failures across the 9 website, 1 Meta, and 1 Telegram tasks."""
    failures: list[str] = []
    publishers = website_stats.get("publishers") or {}
    for pub_name, st in publishers.items():
        if str(st.get("status", "")).upper() == "FAILED":
            err = st.get("error") or "unknown website failure"
            failures.append(f"website:{pub_name}: {err}")
    if len(publishers) < len(WEBSITE_TASKS) and website_stats.get("fatal_error"):
        for pub_name in WEBSITE_TASKS:
            if pub_name not in publishers:
                failures.append(f"website:{pub_name}: {website_stats['fatal_error']}")
    if meta_error:
        failures.append(f"meta: {meta_error}")
    if telegram_error:
        failures.append(f"telegram: {telegram_error}")
    total_sources = len(WEBSITE_TASKS) + 2
    return failures, total_sources


def _infer_execution_type(args: argparse.Namespace, is_dry_run: bool, is_preflight: bool) -> str:
    explicit = (getattr(args, "execution_type", None) or "").strip().lower()
    if explicit:
        return explicit
    if is_preflight:
        return "preflight_only"
    if is_dry_run:
        return "dry_run"
    if getattr(args, "exec_date", None) and not getattr(args, "workflow_execution_id", None):
        return "manual_backfill"
    return "scheduled"


def should_run_huginn_discovery(
    execution_type: str,
    args: argparse.Namespace,
    *,
    is_dry_run: bool,
    is_preflight: bool,
) -> tuple[bool, str]:
    """Restrict automatic Huginn discovery strictly to normal scheduled weekly runs."""
    if is_preflight:
        return False, "Preflight-only execution skips Huginn discovery."
    if getattr(args, "disable_huginn_discovery", False):
        return False, "Huginn discovery explicitly disabled."
    if getattr(args, "force_huginn_discovery", False) or execution_type == "huginn_backfill_recovery":
        return True, "Explicit manual Huginn discovery mode enabled."
    if is_dry_run or execution_type != "scheduled":
        return (
            False,
            f"Huginn weekly discovery is restricted to normal scheduled weekly runs (skipped for {execution_type}).",
        )
    return True, "Normal scheduled weekly collection."


def _build_ingestion_telemetry(
    *,
    pipeline_run_id: str,
    workflow_execution_id: str | None,
    execution_type: str,
    duration_s: float,
    website_stats: dict[str, Any],
    meta_stats: dict[str, Any],
    telegram_stats: dict[str, Any],
    telegram_apify_meta: dict[str, Any],
    existing_sponsors_map: dict[str, dict[str, Any]],
    bq_stats: dict[str, Any] | None,
    huginn_stats: dict[str, Any] | None = None,
    apify_usage_limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build consolidated structured telemetry_json across all 11 required BIM sources."""
    sources: dict[str, Any] = {}
    web_pubs = website_stats.get("publishers") or {}

    for pub, task_id in WEBSITE_TASKS.items():
        st = web_pubs.get(pub)
        if not st:
            sources[pub] = {
                "source_type": "website",
                "task_id": task_id,
                "status": "NOT_RUN",
                "error": website_stats.get("fatal_error"),
            }
            continue
        records = st.pop("_records", None) or []
        p_added, p_updated, p_unchanged = classify_records(
            incoming_rows=records,
            existing_rows_map=existing_sponsors_map,
            business_fields=SPONSORS_BUSINESS_FIELDS,
        )
        raw_status = str(st.get("status", "UNKNOWN")).upper()
        norm_status = (
            "FAILED"
            if raw_status == "FAILED"
            else ("SUCCEEDED_ZERO" if st.get("raw", 0) == 0 else "SUCCEEDED")
        )
        sources[pub] = {
            "source_type": "website",
            "task_id": st.get("task_id") or task_id,
            "apify_run_id": st.get("apify_run_id"),
            "apify_dataset_id": st.get("apify_dataset_id"),
            "apify_actor_id": st.get("apify_actor_id"),
            "apify_status": st.get("apify_status"),
            "status": norm_status,
            "duration_s": st.get("duration_s"),
            "usage_usd": st.get("usage_usd"),
            "raw_items": st.get("raw", 0),
            "parsed_items": st.get("parsed_items", st.get("valid", 0)),
            "eligible_sponsored": st.get("eligible_sponsored", st.get("valid", 0)),
            "new_records": p_added,
            "updated_records": p_updated,
            "unchanged_records": p_unchanged,
            "duplicates": st.get("incoming_duplicates", 0),
            "filtered_rejected": st.get("skipped", 0),
            "invalid_dates": st.get("invalid_dates", 0),
            "outside_window": st.get("outside_window", 0),
            "missing_titles": st.get("missing_titles", 0),
            "missing_urls": st.get("missing_urls", 0),
            "missing_original_sponsors": st.get("missing_original_sponsors", 0),
            "malformed_sponsor_labels": st.get("malformed_sponsor_labels", 0),
            "excessive_text_sponsor_labels": st.get("excessive_text_sponsor_labels", 0),
            "earliest_valid_pub_sgt": st.get("earliest_valid_pub_sgt"),
            "latest_valid_pub_sgt": st.get("latest_valid_pub_sgt"),
            "error": st.get("error"),
        }

    meta_raw_status = str(meta_stats.get("status", "SUCCESS")).upper()
    if meta_raw_status in ("NOT_RUN", "SKIPPED", "UNAVAILABLE"):
        meta_norm_status = meta_raw_status
        meta_not_run = True
    else:
        meta_not_run = False
        meta_norm_status = (
            "FAILED"
            if meta_raw_status == "FAILED"
            else ("SUCCEEDED_ZERO" if meta_stats.get("raw", 0) == 0 else "SUCCEEDED")
        )
    sources["Meta Ads"] = {
        "source_type": "meta",
        "task_id": meta_stats.get("apify_task_id") or META_TASK_ID,
        "apify_run_id": meta_stats.get("apify_run_id"),
        "apify_dataset_id": meta_stats.get("apify_dataset_id"),
        "apify_actor_id": meta_stats.get("apify_actor_id"),
        "apify_status": meta_stats.get("apify_status"),
        "status": meta_norm_status,
        "duration_s": meta_stats.get("duration_s"),
        "usage_usd": meta_stats.get("usage_usd"),
        "raw_items": None if meta_not_run else meta_stats.get("raw", 0),
        "parsed_items": None if meta_not_run else meta_stats.get("parsed_items", meta_stats.get("valid", 0)),
        "eligible_sponsored": None if meta_not_run else meta_stats.get("eligible_sponsored", meta_stats.get("valid", 0)),
        "new_records": None if meta_not_run else meta_stats.get("added", 0),
        "updated_records": None if meta_not_run else meta_stats.get("updated", 0),
        "unchanged_records": None if meta_not_run else meta_stats.get("unchanged", 0),
        "duplicates": None if meta_not_run else meta_stats.get("incoming_duplicates", 0),
        "filtered_rejected": None if meta_not_run else meta_stats.get("skipped", 0),
        "invalid_dates": None if meta_not_run else meta_stats.get("invalid_dates", 0),
        "outside_window": None if meta_not_run else meta_stats.get("outside_window_rejected", 0),
        "missing_titles": None if meta_not_run else meta_stats.get("missing_titles", 0),
        "missing_urls": None if meta_not_run else meta_stats.get("missing_urls", 0),
        "missing_original_sponsors": None if meta_not_run else meta_stats.get("missing_original_sponsors", 0),
        "malformed_sponsor_labels": None if meta_not_run else meta_stats.get("malformed_sponsor_labels", 0),
        "excessive_text_sponsor_labels": None if meta_not_run else meta_stats.get("excessive_text_sponsor_labels", 0),
        "earliest_valid_pub_sgt": meta_stats.get("earliest_valid_pub_sgt"),
        "latest_valid_pub_sgt": meta_stats.get("latest_valid_pub_sgt"),
        "error": meta_stats.get("error"),
    }

    tg_raw_status = str(telegram_stats.get("status", "SUCCESS")).upper()
    if tg_raw_status in ("NOT_RUN", "SKIPPED", "UNAVAILABLE"):
        tg_norm_status = tg_raw_status
        tg_not_run = True
    else:
        tg_not_run = False
        tg_norm_status = (
            "FAILED"
            if tg_raw_status == "FAILED"
            else ("SUCCEEDED_ZERO" if telegram_stats.get("raw_returned", 0) == 0 else "SUCCEEDED")
        )
    sources["Telegram"] = {
        "source_type": "telegram",
        "task_id": telegram_apify_meta.get("apify_task_id") or TELEGRAM_TASK_ID,
        "apify_run_id": telegram_apify_meta.get("apify_run_id"),
        "apify_dataset_id": telegram_apify_meta.get("apify_dataset_id"),
        "apify_actor_id": telegram_apify_meta.get("apify_actor_id"),
        "apify_status": telegram_apify_meta.get("apify_status"),
        "status": tg_norm_status,
        "duration_s": telegram_apify_meta.get("duration_s"),
        "usage_usd": telegram_apify_meta.get("usage_usd"),
        "raw_items": None if tg_not_run else telegram_stats.get("raw_returned", 0),
        "parsed_items": None if tg_not_run else telegram_stats.get("parsed_items", telegram_stats.get("inside_window", 0)),
        "eligible_sponsored": None if tg_not_run else telegram_stats.get("eligible_sponsored", telegram_stats.get("valid_normalized", 0)),
        "new_records": None if tg_not_run else telegram_stats.get("added", 0),
        "updated_records": None if tg_not_run else telegram_stats.get("updated", 0),
        "unchanged_records": None if tg_not_run else telegram_stats.get("unchanged", 0),
        "duplicates": None if tg_not_run else telegram_stats.get("raw_duplicates", 0),
        "filtered_rejected": None if tg_not_run else telegram_stats.get("skipped", 0),
        "invalid_dates": None if tg_not_run else telegram_stats.get("invalid_dates", 0),
        "outside_window": None if tg_not_run else telegram_stats.get("outside_window", 0),
        "missing_titles": None if tg_not_run else telegram_stats.get("missing_titles", 0),
        "missing_urls": None if tg_not_run else telegram_stats.get("missing_urls", 0),
        "missing_original_sponsors": None if tg_not_run else telegram_stats.get("missing_original_sponsors", 0),
        "cta_matchable_records": None if tg_not_run else telegram_stats.get("cta_matchable_records", 0),
        "post_recovery_missing_sponsors": None if tg_not_run else telegram_stats.get("post_recovery_missing_sponsors", telegram_stats.get("missing_original_sponsors", 0)),
        "malformed_sponsor_labels": None if tg_not_run else telegram_stats.get("malformed_sponsor_labels", 0),
        "excessive_text_sponsor_labels": None if tg_not_run else telegram_stats.get("excessive_text_sponsor_labels", 0),
        "earliest_valid_pub_sgt": telegram_stats.get("earliest_valid_pub_sgt"),
        "latest_valid_pub_sgt": telegram_stats.get("latest_valid_pub_sgt"),
        "error": telegram_stats.get("error"),
    }

    cost_values = [s.get("usage_usd") for s in sources.values() if isinstance(s.get("usage_usd"), (int, float))]
    executed_sources = [s for s in sources.values() if s.get("status") not in ("NOT_RUN", "SKIPPED", "UNAVAILABLE")]
    return {
        "schema_version": "2.5",
        "ingestion": {
            "pipeline_run_id": pipeline_run_id,
            "workflow_execution_id": workflow_execution_id,
            "execution_type": execution_type,
            "cloud_run_execution": os.environ.get("CLOUD_RUN_EXECUTION"),
            "image_digest": os.environ.get("BIM_IMAGE_DIGEST"),
            "duration_s": round(duration_s, 2),
            "bigquery": bq_stats or {},
            "apify_cost_usd": round(sum(cost_values), 6) if cost_values else None,
            "apify_cost_complete": bool(executed_sources) and len(cost_values) == len(executed_sources),
            "apify_usage_limits": apify_usage_limits or {},
        },
        "sources": sources,
        "huginn_discovery": huginn_stats or {"enabled": False, "status": "SKIPPED"},
    }


def _write_failure_audit(
    bq: BQClient | None,
    *,
    is_dry_run: bool,
    pipeline_run_id: str,
    mode: str,
    reporting_start_dt: datetime,
    reporting_end_dt: datetime,
    meta_start_dt: datetime,
    meta_end_dt: datetime,
    website_stats: dict[str, Any],
    meta_stats: dict[str, Any],
    telegram_stats: dict[str, Any],
    status: str,
    started_at_iso: str,
    error_message: str | None,
    apify_runs_summary: dict[str, Any],
    workflow_execution_id: str | None = None,
    execution_type: str | None = None,
    telemetry: dict[str, Any] | None = None,
) -> None:
    if is_dry_run or bq is None:
        return
    completed_at_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    audit_row = {
        "pipeline_run_id": pipeline_run_id,
        "mode": mode,
        "window_start": to_utc_timestamp_str(reporting_start_dt),
        "window_end": to_utc_timestamp_str(reporting_end_dt),
        "meta_window_start": to_utc_timestamp_str(meta_start_dt),
        "meta_window_end": to_utc_timestamp_str(meta_end_dt),
        "website_stats_json": json.dumps(website_stats, ensure_ascii=False),
        "meta_stats_json": json.dumps(meta_stats, ensure_ascii=False),
        "telegram_stats_json": json.dumps(telegram_stats, ensure_ascii=False),
        "status": status,
        "started_at": started_at_iso,
        "completed_at": completed_at_iso,
        "error_message": error_message[:4000] if error_message else None,
        "apify_runs_json": json.dumps(apify_runs_summary, ensure_ascii=False),
        "workflow_execution_id": workflow_execution_id,
        "execution_type": execution_type,
        "telemetry_json": json.dumps(telemetry, ensure_ascii=False) if telemetry is not None else None,
    }
    bq.log_pipeline_run(audit_row)


def main() -> int:
    args = parse_args()
    mode = args.mode
    is_dry_run = args.dry_run or mode == "dry-run"
    is_preflight = bool(args.preflight_only)

    run_uuid = uuid.uuid4().hex[:8]
    started_at_dt = datetime.now(timezone.utc)
    started_at_iso = started_at_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    pipeline_run_id = (args.pipeline_run_id or "").strip() or f"run_{started_at_dt.strftime('%Y%m%d_%H%M%S')}_{run_uuid}"
    workflow_execution_id = (args.workflow_execution_id or "").strip() or None
    execution_type = _infer_execution_type(args, is_dry_run, is_preflight)

    print("==================================================")
    print("BIM INGESTION PIPELINE (Website + Meta + Telegram)")
    print(f"Pipeline Run ID: {pipeline_run_id}")
    print(f"Mode:            {mode.upper()}{' (DRY-RUN)' if is_dry_run else ''}{' (PREFLIGHT-ONLY)' if is_preflight else ''}")
    print(f"Target Dataset:  {args.project}.{args.dataset}")
    print(f"Exec Date:       {args.exec_date or 'Auto (Current Monday SGT)'}")
    print(f"Started at:      {started_at_iso}")
    print("==================================================\n")

    exec_d = date.fromisoformat(args.exec_date) if args.exec_date else None
    reporting_start_dt, reporting_end_dt = get_weekly_datetime_window(exec_d)
    meta_start_dt, meta_end_dt = reporting_start_dt, reporting_end_dt

    website_stats: dict[str, Any] = {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0, "publishers": {}}
    meta_stats: dict[str, Any] = {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0}
    telegram_stats: dict[str, Any] = {
        "raw_returned": 0,
        "raw_new": 0,
        "raw_duplicates": 0,
        "inside_window": 0,
        "outside_window": 0,
        "valid_normalized": 0,
        "skipped": 0,
    }
    telegram_apify_meta: dict[str, str] = {}
    empty_runs_summary = {"website_publishers": {}, "meta": {}, "telegram": {}}

    bq: BQClient | None = None
    try:
        bq = BQClient(project_id=args.project, dataset_id=args.dataset)
        apify = ApifyClient()
        print("Running Apify authentication and task access preflight (0 paid actor runs)...")
        preflight_info = apify.preflight_check(all_configured_task_ids(), verify_tasks=True)
        lim_info = preflight_info.get("usage_limits") or {}
        curr_usd = lim_info.get("current_monthly_usage_usd")
        max_usd = lim_info.get("max_monthly_usage_usd")
        headroom = lim_info.get("headroom_usd")
        lim_str = f" | usage=${curr_usd:.2f}/${max_usd:.2f} (headroom=${headroom:.2f})" if curr_usd is not None and max_usd is not None else ""
        print(
            f"Apify preflight OK: account={preflight_info.get('username')}{lim_str} "
            f"| tasks_verified={preflight_info.get('tasks_verified')}/{len(all_configured_task_ids())}\n"
        )
    except ApifyUsageLimitError as exc:
        err_msg = f"Apify monthly usage limit reached: {exc}"
        print(f"BIM_INGESTION_LIMIT_FAILURE: {err_msg}")
        if not is_preflight:
            duration_s = (datetime.now(timezone.utc) - started_at_dt).total_seconds()
            fail_telemetry = _build_ingestion_telemetry(
                pipeline_run_id=pipeline_run_id,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                duration_s=duration_s,
                website_stats={**website_stats, "fatal_error": err_msg},
                meta_stats={**meta_stats, "status": "FAILED", "error": err_msg},
                telegram_stats={**telegram_stats, "status": "FAILED", "error": err_msg},
                telegram_apify_meta=telegram_apify_meta,
                existing_sponsors_map={},
                bq_stats=bq.get_bq_usage_stats() if bq is not None else {},
                apify_usage_limits=getattr(exc, "limits_info", None) or {},
            )
            _write_failure_audit(
                bq,
                is_dry_run=is_dry_run,
                pipeline_run_id=pipeline_run_id,
                mode=mode,
                reporting_start_dt=reporting_start_dt,
                reporting_end_dt=reporting_end_dt,
                meta_start_dt=meta_start_dt,
                meta_end_dt=meta_end_dt,
                website_stats=website_stats,
                meta_stats=meta_stats,
                telegram_stats=telegram_stats,
                status="FAILED",
                started_at_iso=started_at_iso,
                error_message=err_msg,
                apify_runs_summary=empty_runs_summary,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                telemetry=fail_telemetry,
            )
        return 1
    except ApifyAuthError as exc:
        err_msg = f"Apify authentication preflight failed: {exc}"
        print(f"BIM_INGESTION_AUTH_FAILURE: {err_msg}")
        if not is_preflight:
            duration_s = (datetime.now(timezone.utc) - started_at_dt).total_seconds()
            fail_telemetry = _build_ingestion_telemetry(
                pipeline_run_id=pipeline_run_id,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                duration_s=duration_s,
                website_stats={**website_stats, "fatal_error": err_msg},
                meta_stats={**meta_stats, "status": "FAILED", "error": err_msg},
                telegram_stats={**telegram_stats, "status": "FAILED", "error": err_msg},
                telegram_apify_meta=telegram_apify_meta,
                existing_sponsors_map={},
                bq_stats=bq.get_bq_usage_stats() if bq is not None else {},
            )
            _write_failure_audit(
                bq,
                is_dry_run=is_dry_run,
                pipeline_run_id=pipeline_run_id,
                mode=mode,
                reporting_start_dt=reporting_start_dt,
                reporting_end_dt=reporting_end_dt,
                meta_start_dt=meta_start_dt,
                meta_end_dt=meta_end_dt,
                website_stats=website_stats,
                meta_stats=meta_stats,
                telegram_stats=telegram_stats,
                status="FAILED",
                started_at_iso=started_at_iso,
                error_message=err_msg,
                apify_runs_summary=empty_runs_summary,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                telemetry=fail_telemetry,
            )
        return 1
    except Exception as exc:
        err_msg = f"Pipeline initialization / preflight error: {exc}"
        print(f"BIM_INGESTION_FAILURE: {err_msg}")
        if not is_preflight:
            duration_s = (datetime.now(timezone.utc) - started_at_dt).total_seconds()
            fail_telemetry = _build_ingestion_telemetry(
                pipeline_run_id=pipeline_run_id,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                duration_s=duration_s,
                website_stats={**website_stats, "fatal_error": err_msg},
                meta_stats={**meta_stats, "status": "FAILED", "error": err_msg},
                telegram_stats={**telegram_stats, "status": "FAILED", "error": err_msg},
                telegram_apify_meta=telegram_apify_meta,
                existing_sponsors_map={},
                bq_stats=bq.get_bq_usage_stats() if bq is not None else {},
            )
            _write_failure_audit(
                bq,
                is_dry_run=is_dry_run,
                pipeline_run_id=pipeline_run_id,
                mode=mode,
                reporting_start_dt=reporting_start_dt,
                reporting_end_dt=reporting_end_dt,
                meta_start_dt=meta_start_dt,
                meta_end_dt=meta_end_dt,
                website_stats=website_stats,
                meta_stats=meta_stats,
                telegram_stats=telegram_stats,
                status="FAILED",
                started_at_iso=started_at_iso,
                error_message=err_msg,
                apify_runs_summary=empty_runs_summary,
                workflow_execution_id=workflow_execution_id,
                execution_type=execution_type,
                telemetry=fail_telemetry,
            )
        return 1

    longest_active_start = bq.fetch_longest_active_meta_start(reporting_start_dt.date())
    meta_start_dt, meta_end_dt = get_meta_refresh_datetime_window(
        exec_date=exec_d,
        earliest_active_date=longest_active_start,
    )

    print(f"Reporting Window (SGT):   {reporting_start_dt.isoformat()} -> {reporting_end_dt.isoformat()}")
    print(f"Meta Refresh Window(SGT): {meta_start_dt.isoformat()} -> {meta_end_dt.isoformat()}\n")

    if is_preflight:
        list(bq.client.query(f"SELECT COUNT(1) AS n FROM `{args.project}.{args.dataset}.{DEFAULT_SPONSORS_TABLE}`").result())
        existing_raw_count = len(bq.fetch_existing_raw_telegram_ids())
        print(
            f"BIM_INGESTION_PREFLIGHT_OK: BigQuery verified (raw telegram IDs={existing_raw_count}). "
            "No paid Apify tasks started and no BigQuery writes performed."
        )
        return 0

    existing_raw_telegram_ids = bq.fetch_existing_raw_telegram_ids()
    print(f"Fetched {len(existing_raw_telegram_ids)} existing raw Telegram post_ids from raw_ingestion.telegram_posts.\n")

    website_sponsors: list[dict[str, Any]] = []
    meta_sponsors: list[dict[str, Any]] = []
    meta_records: list[dict[str, Any]] = []
    telegram_raw_rows: list[dict[str, Any]] = []
    telegram_sponsors: list[dict[str, Any]] = []

    meta_error: str | None = None
    telegram_error: str | None = None
    auth_error_seen: str | None = None
    limit_error_seen: str | None = None

    print("Executing Website scrapers, Meta Ads scraper, and Telegram scraper in parallel...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        fut_web = executor.submit(
            run_website_pipeline,
            apify_client=apify,
            window_start=reporting_start_dt,
            window_end=reporting_end_dt,
            max_workers=args.concurrency,
        )
        fut_meta = executor.submit(
            run_meta_pipeline,
            apify_client=apify,
            window_start=meta_start_dt,
            window_end=meta_end_dt,
        )
        fut_telegram = executor.submit(
            run_telegram_pipeline,
            apify_client=apify,
            window_start=reporting_start_dt,
            window_end=reporting_end_dt,
            existing_raw_post_ids=existing_raw_telegram_ids,
        )

        try:
            website_sponsors, website_stats = fut_web.result()
        except ApifyUsageLimitError as exc:
            limit_error_seen = str(exc)
            website_stats["fatal_error"] = apify._sanitize(str(exc))
        except ApifyAuthError as exc:
            auth_error_seen = str(exc)
            website_stats["fatal_error"] = apify._sanitize(str(exc))
        except Exception as exc:
            website_stats["fatal_error"] = apify._sanitize(str(exc))
            print(f"ERROR: Website pipeline failed: {website_stats['fatal_error']}")

        try:
            meta_sponsors, meta_records, meta_stats = fut_meta.result()
        except ApifyUsageLimitError as exc:
            limit_error_seen = str(exc)
            meta_error = apify._sanitize(str(exc))
            meta_stats["status"] = "FAILED"
            meta_stats["error"] = meta_error
        except ApifyAuthError as exc:
            auth_error_seen = str(exc)
            meta_error = apify._sanitize(str(exc))
            meta_stats["status"] = "FAILED"
            meta_stats["error"] = meta_error
        except Exception as exc:
            meta_error = apify._sanitize(str(exc))
            meta_stats["status"] = "FAILED"
            meta_stats["error"] = meta_error
            print(f"ERROR: Meta pipeline failed: {meta_error}")

        try:
            telegram_raw_rows, telegram_sponsors, telegram_stats, telegram_apify_meta = fut_telegram.result()
        except ApifyUsageLimitError as exc:
            limit_error_seen = str(exc)
            telegram_error = apify._sanitize(str(exc))
            telegram_stats["status"] = "FAILED"
            telegram_stats["error"] = telegram_error
        except ApifyAuthError as exc:
            auth_error_seen = str(exc)
            telegram_error = apify._sanitize(str(exc))
            telegram_stats["status"] = "FAILED"
            telegram_stats["error"] = telegram_error
        except Exception as exc:
            telegram_error = apify._sanitize(str(exc))
            telegram_stats["status"] = "FAILED"
            telegram_stats["error"] = telegram_error
            print(f"ERROR: Telegram pipeline failed: {telegram_error}")

    source_failures, total_sources = evaluate_collection_failures(website_stats, meta_error, telegram_error)

    print("\nFetching existing target records from BigQuery for statistics classification...")
    existing_sponsors_map = bq.fetch_existing_records_map(DEFAULT_SPONSORS_TABLE)
    existing_meta_map = bq.fetch_existing_records_map(DEFAULT_META_TABLE)
    deleted_ids, deleted_urls = (
        bq.fetch_deleted_record_ids()
        if hasattr(bq, "fetch_deleted_record_ids")
        else (set(), set())
    )

    huginn_sponsors: list[dict[str, Any]] = []
    huginn_social_hints: dict[str, list[str]] = {}
    run_huginn, huginn_gate_reason = should_run_huginn_discovery(
        execution_type,
        args,
        is_dry_run=is_dry_run,
        is_preflight=is_preflight,
    )
    huginn_stats: dict[str, Any] = {"enabled": False, "status": "SKIPPED", "skip_reason": huginn_gate_reason}
    if run_huginn:
        try:
            print("Running supplementary Huginn BigQuery sponsored-content discovery (read-only)...")
            huginn_sponsors, huginn_stats = run_huginn_discovery(
                bq_client=getattr(bq, "client", None),
                window_start_utc=reporting_start_dt,
                window_end_utc=reporting_end_dt,
                existing_sponsors_map=existing_sponsors_map,
                current_website_rows=website_sponsors,
                deleted_ids=deleted_ids,
                deleted_urls=deleted_urls,
                project_id=args.project,
                huginn_table=getattr(args, "huginn_table", DEFAULT_HUGINN_TABLE),
                lookback_days=int(getattr(args, "huginn_lookback_days", DEFAULT_HUGINN_LOOKBACK_DAYS)),
                out_social_hints=huginn_social_hints,
            )
            huginn_stats["cta_recovery_hints_count"] = len(huginn_social_hints)
            print(
                f"Huginn discovery {huginn_stats.get('status')}: "
                f"Method A (confirmed={huginn_stats.get('method_a_confirmed', 0)}), "
                f"Method B (posts={huginn_stats.get('method_b_total_posts_discovered', 0)}, "
                f"links={huginn_stats.get('method_b_related_links_created', 0)}), "
                f"total_recovered_records={len(huginn_sponsors)}"
            )
        except Exception as exc:
            print(f"[WARNING] Supplementary Huginn discovery failed, continuing primary pipeline: {exc}")
            huginn_sponsors = []
            huginn_social_hints = {}
            huginn_stats = {
                "enabled": True,
                "status": "FAILED",
                "error": str(exc),
                "method_a_confirmed": 0,
                "method_b_total_posts_discovered": 0,
                "method_b_related_links_created": 0,
            }
    else:
        print(f"Skipping Huginn discovery: {huginn_gate_reason}")

    from normalizers.telegram_normalizer import enrich_telegram_sponsors_from_cta_articles
    from ingestion_stats import evaluate_sponsor_extraction_quality

    # Measure CTA-recoverable Telegram sponsor attribution on a copy without overwriting
    # original Telegram sponsors_raw provenance (BIMV22Matcher inherits CTA hints in industry_output).
    tg_cta_preview = [dict(r) for r in telegram_sponsors]
    tg_cta_matchable = enrich_telegram_sponsors_from_cta_articles(
        tg_cta_preview,
        website_sponsors + huginn_sponsors + list(existing_sponsors_map.values()),
        extra_url_sponsors=huginn_social_hints,
    )
    telegram_stats["cta_matchable_records"] = tg_cta_matchable
    if tg_cta_matchable:
        post_qual = evaluate_sponsor_extraction_quality(tg_cta_preview)
        telegram_stats["post_recovery_missing_sponsors"] = post_qual["missing_original_sponsors"]
        print(
            f"Observed {tg_cta_matchable} Telegram posts recoverable via canonical linked CTA articles "
            f"(retaining original sponsors_raw provenance in BigQuery)."
        )

    combined_sponsors_map: dict[str, dict[str, Any]] = {}
    for rec in website_sponsors + meta_sponsors + telegram_sponsors:
        rec_id = rec["record_id"]
        if rec_id not in combined_sponsors_map or (rec.get("scraped_at") or "") >= (
            combined_sponsors_map[rec_id].get("scraped_at") or ""
        ):
            combined_sponsors_map[rec_id] = rec
    for rec in huginn_sponsors:
        rec_id = rec["record_id"]
        if rec_id not in combined_sponsors_map:
            combined_sponsors_map[rec_id] = rec
        else:
            existing_rc = list(combined_sponsors_map[rec_id].get("related_content") or [])
            new_rc = list(rec.get("related_content") or [])
            if new_rc:
                merged_rc = {r["related_record_id"]: r for r in existing_rc + new_rc if r.get("related_record_id")}
                combined_sponsors_map[rec_id]["related_content"] = list(merged_rc.values())

    final_sponsors_list = list(combined_sponsors_map.values())

    web_added, web_updated, web_unchanged = classify_records(
        incoming_rows=website_sponsors,
        existing_rows_map=existing_sponsors_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )
    hug_added, hug_updated, hug_unchanged = classify_records(
        incoming_rows=huginn_sponsors,
        existing_rows_map=existing_sponsors_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )
    if isinstance(huginn_stats, dict) and huginn_stats.get("enabled"):
        huginn_stats["added"] = hug_added
        huginn_stats["updated"] = hug_updated
        huginn_stats["unchanged"] = hug_unchanged

    meta_added, meta_updated, meta_unchanged = classify_meta_records(
        incoming_meta_records=meta_records,
        incoming_meta_sponsors=meta_sponsors,
        existing_meta_map=existing_meta_map,
        existing_sponsors_map=existing_sponsors_map,
    )
    tg_added, tg_updated, tg_unchanged = classify_records(
        incoming_rows=telegram_sponsors,
        existing_rows_map=existing_sponsors_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )

    website_stats["apify_added"] = web_added
    website_stats["huginn_added"] = hug_added
    website_stats["added"] = web_added + hug_added
    website_stats["updated"] = web_updated + hug_updated
    website_stats["unchanged"] = web_unchanged + hug_unchanged

    meta_stats["added"] = meta_added
    meta_stats["updated"] = meta_updated
    meta_stats["unchanged"] = meta_unchanged

    telegram_stats["added"] = tg_added
    telegram_stats["updated"] = tg_updated
    telegram_stats["unchanged"] = tg_unchanged

    apify_runs_summary = {
        "website_publishers": {
            pub: {
                "task_id": st.get("task_id"),
                "apify_run_id": st.get("apify_run_id"),
                "apify_dataset_id": st.get("apify_dataset_id"),
                "status": st.get("status", "SUCCESS"),
            }
            for pub, st in website_stats.get("publishers", {}).items()
        },
        "meta": {
            "task_id": meta_stats.get("apify_task_id"),
            "apify_run_id": meta_stats.get("apify_run_id"),
            "apify_dataset_id": meta_stats.get("apify_dataset_id"),
            "status": meta_stats.get("status", "SUCCESS"),
        },
        "telegram": {**telegram_apify_meta, "status": telegram_stats.get("status", "SUCCESS")},
    }

    if limit_error_seen or auth_error_seen or len(source_failures) >= total_sources:
        overall_status = "FAILED"
        error_msg = limit_error_seen or auth_error_seen or "; ".join(source_failures)
        if limit_error_seen:
            print(f"BIM_INGESTION_LIMIT_FAILURE: {error_msg}")
        elif auth_error_seen:
            print(f"BIM_INGESTION_AUTH_FAILURE: {error_msg}")
        else:
            print(f"BIM_INGESTION_FAILURE: {error_msg}")
    else:
        merge_failed_msg: str | None = None
        if is_dry_run:
            print("\nDRY RUN COMPLETE: Production BigQuery tables were NOT modified.")
        else:
            try:
                print("\nExecuting BigQuery MERGE transaction into production tables...")
                bq.merge_records(
                    pipeline_run_id=pipeline_run_id,
                    sponsor_rows=final_sponsors_list,
                    meta_rows=meta_records,
                    raw_telegram_rows=telegram_raw_rows,
                )
                if meta_stats.get("apify_run_id") and meta_stats.get("valid", 0) > 0:
                    bq.reconcile_meta_lifecycle(latest_apify_run_id=meta_stats["apify_run_id"])
            except Exception as exc:
                merge_failed_msg = apify._sanitize(str(exc))
                print(f"BIM_INGESTION_FAILURE: BigQuery MERGE transaction failed: {merge_failed_msg}")

        if merge_failed_msg:
            overall_status = "FAILED"
            error_msg = merge_failed_msg
        elif source_failures:
            overall_status = "PARTIAL_FAILURE"
            error_msg = f"{len(source_failures)}/{total_sources} sources failed: " + "; ".join(source_failures)
            print(f"BIM_INGESTION_PARTIAL_FAILURE: {error_msg}")
        else:
            overall_status = "SUCCESS"
            error_msg = None

    summary_report = format_ingestion_summary_report(
        website_stats=website_stats,
        meta_stats=meta_stats,
        telegram_stats=telegram_stats,
        merge_status=overall_status,
    )
    print("\n" + summary_report + "\n")

    bq_usage = bq.get_bq_usage_stats()
    if isinstance(huginn_stats, dict):
        bq_usage["bytes_processed"] = int(bq_usage.get("bytes_processed") or 0) + int(huginn_stats.get("bq_bytes_processed") or 0)
        bq_usage["bytes_billed"] = int(bq_usage.get("bytes_billed") or 0) + int(huginn_stats.get("bq_bytes_billed") or 0)
        bq_usage["query_count"] = int(bq_usage.get("query_count") or 0) + int(huginn_stats.get("bq_query_count") or 0)

    duration_s = (datetime.now(timezone.utc) - started_at_dt).total_seconds()
    run_telemetry = _build_ingestion_telemetry(
        pipeline_run_id=pipeline_run_id,
        workflow_execution_id=workflow_execution_id,
        execution_type=execution_type,
        duration_s=duration_s,
        website_stats=website_stats,
        meta_stats=meta_stats,
        telegram_stats=telegram_stats,
        telegram_apify_meta=telegram_apify_meta,
        existing_sponsors_map=existing_sponsors_map,
        bq_stats=bq_usage,
        huginn_stats=huginn_stats,
        apify_usage_limits=preflight_info.get("usage_limits") if "preflight_info" in locals() else None,
    )

    _write_failure_audit(
        bq,
        is_dry_run=is_dry_run,
        pipeline_run_id=pipeline_run_id,
        mode=mode,
        reporting_start_dt=reporting_start_dt,
        reporting_end_dt=reporting_end_dt,
        meta_start_dt=meta_start_dt,
        meta_end_dt=meta_end_dt,
        website_stats=website_stats,
        meta_stats=meta_stats,
        telegram_stats=telegram_stats,
        status=overall_status,
        started_at_iso=started_at_iso,
        error_message=error_msg,
        apify_runs_summary=apify_runs_summary,
        workflow_execution_id=workflow_execution_id,
        execution_type=execution_type,
        telemetry=run_telemetry,
    )

    if overall_status != "SUCCESS":
        return 1

    print(f"BIM_INGESTION_SUCCESS: Pipeline run {pipeline_run_id} finished cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
