"""
BIM V2.2 Production Industry Classifier Entrypoint.
Runs as a Google Cloud Run Job (bim-industry-classifier) or locally.
Uses BIMV22Matcher directly against BigQuery branded_content.dictionary with
zero legacy cache reuse and zero automatic dictionary mutation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from google.cloud import bigquery

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.bim_v2_2_engine import BIMV22Matcher, canonicalize_url, clean_safe_exact, strip_corp_and_country
from agents.bim_v2_2_pipeline import build_v2_2_industry_output
from agents.input_adapters import INDUSTRY_OUTPUT_COLUMNS, _bq_client, _job_to_dataframe

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bim_v2_2_classifier")

RETENTION_CUTOFF_UTC_SQL = "TIMESTAMP('2025-12-31 16:00:00+00')"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="BIM V2.2 Industry Classifier - Cloud Run Pipeline")
    parser.add_argument(
        "--only-unclassified",
        action="store_true",
        default=os.getenv("ONLY_UNCLASSIFIED", "true").lower() in ("true", "1", "yes"),
        help="Process only retained 2026+ records not yet in industry_output",
    )
    parser.add_argument("--all-records", action="store_true", help="Reclassify all retained 2026+ records")
    parser.add_argument("--record-ids", type=str, default=os.getenv("RECORD_IDS", ""))
    parser.add_argument("--start-date", type=str, default=os.getenv("START_DATE", ""))
    parser.add_argument("--end-date", type=str, default=os.getenv("END_DATE", ""))
    parser.add_argument("--limit", type=int, default=int(os.getenv("ROW_LIMIT", "0") or "0"))
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.getenv("DRY_RUN", "false").lower() in ("true", "1", "yes"),
    )
    parser.add_argument("--gcp-project", type=str, default=os.getenv("GCP_PROJECT", "asiaone-generative-ai"))
    parser.add_argument("--dataset", type=str, default=os.getenv("BQ_DATASET", "branded_content"))
    parser.add_argument("--dict-table", type=str, default=os.getenv("BQ_DICTIONARY_TABLE", "dictionary"))
    parser.add_argument("--output-table", type=str, default=os.getenv("BQ_INDUSTRY_OUTPUT_TABLE", "industry_output"))
    parser.add_argument("--pipeline-run-id", type=str, default=os.getenv("PIPELINE_RUN_ID", ""))
    parser.add_argument("--workflow-execution-id", type=str, default=os.getenv("WORKFLOW_EXECUTION_ID", ""))
    parser.add_argument("--execution-type", type=str, default=os.getenv("EXECUTION_TYPE", ""))
    return parser.parse_args()


def _new_bq_stats() -> dict[str, int]:
    return {
        "query_count": 0,
        "bytes_processed": 0,
        "bytes_billed": 0,
        "cache_hits": 0,
        "query_duration_ms": 0,
    }


def _record_bq_job(job: Any, bq_stats: dict[str, int] | None, t0: float | None = None) -> None:
    if bq_stats is None or job is None:
        return
    bq_stats["query_count"] += 1
    bq_stats["bytes_processed"] += int(getattr(job, "total_bytes_processed", 0) or 0)
    bq_stats["bytes_billed"] += int(getattr(job, "total_bytes_billed", 0) or 0)
    if getattr(job, "cache_hit", False):
        bq_stats["cache_hits"] += 1
    if t0 is not None:
        bq_stats["query_duration_ms"] += int(round((time.perf_counter() - t0) * 1000))


def _query_to_df(
    client: bigquery.Client,
    sql: str,
    job_config: bigquery.QueryJobConfig | None = None,
    bq_stats: dict[str, int] | None = None,
) -> pd.DataFrame:
    t0 = time.perf_counter()
    job = client.query(sql, job_config=job_config) if job_config else client.query(sql)
    df = _job_to_dataframe(job)
    _record_bq_job(job, bq_stats, t0)
    return df


def compute_dictionary_fingerprint(dict_df: pd.DataFrame) -> dict[str, Any]:
    """Compute stable count and SHA-256 fingerprint for the authoritative dictionary."""
    if dict_df is None or dict_df.empty:
        return {"count": 0, "sha256": hashlib.sha256(b"").hexdigest()}
    cols = [c for c in ("sponsor_id", "normalized_sponsor", "industry", "aliases") if c in dict_df.columns]
    if not cols:
        cols = sorted(dict_df.columns.tolist())

    def _cell_str(v: Any) -> str:
        if v is None or BIMV22Matcher._is_na_scalar(v):
            return ""
        if hasattr(v, "tolist") and not isinstance(v, (str, bytes)):
            v = v.tolist()
        if isinstance(v, (list, tuple)):
            return ",".join("" if x is None else str(x).strip() for x in v)
        return str(v).strip()

    rows = []
    for _, r in dict_df[cols].iterrows():
        rows.append("|".join(_cell_str(r[c]) for c in cols))
    rows.sort()
    payload = "\n".join(rows).encode("utf-8")
    return {"count": int(len(dict_df)), "sha256": hashlib.sha256(payload).hexdigest()}


LEGACY_UNEXPECTED_METHODS = {
    "stage1_exact",
    "stage3_accepted_existing",
    "stage3_assigned",
    "blank_sponsor",
}


def classify_review_reason(method: str, has_raw_sponsor: bool = True) -> str:
    """Maps a flagged classification row into operational review-reason buckets."""
    m = str(method or "").strip()
    if "Error Fallback" in m or "(No AI)" in m:
        return "gemini_or_grounding_failure"
    if m.startswith("Missing Disclosure"):
        if "Insufficient Evidence" in m or "Non-Sponsored" in m:
            return "missing_sponsorship_evidence"
        return "missing_original_sponsor"
    if "Tier 6: Grounded Gemini New Entity" in m or "Tier 5: Recovered Sponsor Unmatched" in m:
        return "genuine_new_sponsor"
    if "Quarantined" in m or "Tier 1:" in m:
        return "ambiguous_identity"
    if not has_raw_sponsor:
        return "missing_original_sponsor"
    return "existing_matching_difficulty"


def summarize_classifier_output(
    out_df: pd.DataFrame,
    content_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Summarize classification methods, review reasons, per-publisher breakdowns, and legacy-method checks."""
    method_counts: dict[str, int] = {}
    unexpected_methods: list[str] = []
    by_publisher: dict[str, dict[str, int]] = {}
    review_reasons: dict[str, int] = {
        "genuine_new_sponsor": 0,
        "missing_original_sponsor": 0,
        "missing_sponsorship_evidence": 0,
        "existing_matching_difficulty": 0,
        "ambiguous_identity": 0,
        "gemini_or_grounding_failure": 0,
    }

    if out_df is None or out_df.empty:
        return {
            "method_counts": method_counts,
            "unexpected_legacy_methods": unexpected_methods,
            "by_publisher": by_publisher,
            "review_reason_breakdown": review_reasons,
        }

    pub_map: dict[str, str] = {}
    missing_raw_map: dict[str, bool] = {}
    if content_df is not None and not content_df.empty:
        for _, crow in content_df.iterrows():
            rid = str(crow.get("record_id") or "").strip()
            pub = str(crow.get("publisher") or "").strip() if "publisher" in content_df.columns else ""
            if rid and pub:
                pub_map[rid] = pub
            if rid:
                missing_raw_map[rid] = len(_norm_str_list(crow.get("sponsors_raw"))) == 0

    seen_pub_rids: dict[str, set[str]] = {}
    for _, row in out_df.iterrows():
        method = str(row.get("method") or "").strip() or "unknown"
        method_counts[method] = method_counts.get(method, 0) + 1
        if method in LEGACY_UNEXPECTED_METHODS and method not in unexpected_methods:
            unexpected_methods.append(method)

        rid = str(row.get("record_id") or "").strip()
        pub = pub_map.get(rid) or (rid.split("_", 1)[0] if "_" in rid else "unknown")
        bucket = by_publisher.setdefault(
            pub,
            {
                "records": 0,
                "output_rows": 0,
                "no_review": 0,
                "review_flagged": 0,
                "missing_disclosure": 0,
                "original_missing_sponsor": 0,
                "unresolved": 0,
            },
        )
        rset = seen_pub_rids.setdefault(pub, set())
        if rid and rid not in rset:
            rset.add(rid)
            bucket["records"] += 1
            if missing_raw_map.get(rid, False):
                bucket["original_missing_sponsor"] += 1
        bucket["output_rows"] += 1
        rflag = str(row.get("review_flag") or "").strip()
        if rflag == "No Review":
            bucket["no_review"] += 1
        else:
            bucket["review_flagged"] += 1
            has_raw = not missing_raw_map.get(rid, False)
            reason_key = classify_review_reason(method, has_raw_sponsor=has_raw)
            review_reasons[reason_key] = review_reasons.get(reason_key, 0) + 1
        if method.startswith("Missing Disclosure"):
            bucket["missing_disclosure"] += 1
        elif "Unresolved" in method or "Fallback" in method:
            bucket["unresolved"] += 1

    return {
        "method_counts": method_counts,
        "unexpected_legacy_methods": unexpected_methods,
        "by_publisher": by_publisher,
        "review_reason_breakdown": review_reasons,
    }


def _infer_classifier_execution_type(args: argparse.Namespace) -> str:
    explicit = str(getattr(args, "execution_type", "") or "").strip()
    if explicit:
        return explicit
    if getattr(args, "dry_run", False):
        return "dry_run"
    if getattr(args, "workflow_execution_id", ""):
        return "scheduled"
    return "manual_classifier"


def record_classifier_telemetry(
    client: bigquery.Client,
    project: str,
    dataset: str,
    telemetry: dict[str, Any],
    pipeline_run_id: str = "",
    workflow_execution_id: str = "",
    execution_type: str = "manual_classifier",
    bq_stats: dict[str, int] | None = None,
) -> str | None:
    """Idempotently attach classifier telemetry onto matching ingestion_runs row or create a standalone row."""
    target_client = client
    table_ref = f"`{project}.{dataset}.ingestion_runs`"
    target_run_id: str | None = None
    existing_payload: dict[str, Any] = {}

    if pipeline_run_id:
        find_sql = f"""
        SELECT pipeline_run_id, TO_JSON_STRING(telemetry_json) AS telemetry_str
        FROM {table_ref}
        WHERE pipeline_run_id = @pipeline_run_id
        LIMIT 1
        """
        df = _query_to_df(
            target_client,
            find_sql,
            bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("pipeline_run_id", "STRING", pipeline_run_id)]
            ),
            bq_stats=bq_stats,
        )
        if not df.empty:
            target_run_id = str(df.iloc[0]["pipeline_run_id"])
            raw_json = df.iloc[0].get("telemetry_str")
            if raw_json:
                try:
                    existing_payload = json.loads(str(raw_json)) or {}
                except Exception:
                    existing_payload = {}
    elif workflow_execution_id:
        find_sql = f"""
        SELECT pipeline_run_id, TO_JSON_STRING(telemetry_json) AS telemetry_str
        FROM {table_ref}
        WHERE workflow_execution_id = @wf_id
        ORDER BY started_at DESC
        LIMIT 1
        """
        df = _query_to_df(
            target_client,
            find_sql,
            bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("wf_id", "STRING", workflow_execution_id)]),
            bq_stats=bq_stats,
        )
        if not df.empty:
            target_run_id = str(df.iloc[0]["pipeline_run_id"])
            raw_json = df.iloc[0].get("telemetry_str")
            if raw_json:
                try:
                    existing_payload = json.loads(str(raw_json)) or {}
                except Exception:
                    existing_payload = {}

    if target_run_id:
        if not isinstance(existing_payload, dict):
            existing_payload = {}
        existing_payload["classifier"] = telemetry
        upd_sql = f"""
        UPDATE {table_ref}
        SET telemetry_json = PARSE_JSON(@telemetry_json),
            workflow_execution_id = COALESCE(NULLIF(@wf_id, ''), workflow_execution_id),
            execution_type = COALESCE(NULLIF(@exec_type, ''), execution_type)
        WHERE pipeline_run_id = @pipeline_run_id
        """
        t0 = time.perf_counter()
        job = target_client.query(
            upd_sql,
            job_config=bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("telemetry_json", "STRING", json.dumps(existing_payload)),
                    bigquery.ScalarQueryParameter("wf_id", "STRING", workflow_execution_id or ""),
                    bigquery.ScalarQueryParameter("exec_type", "STRING", execution_type or ""),
                    bigquery.ScalarQueryParameter("pipeline_run_id", "STRING", target_run_id),
                ]
            ),
        )
        job.result()
        _record_bq_job(job, bq_stats, t0)
        return target_run_id

    standalone_run_id = pipeline_run_id or f"clf_{uuid.uuid4().hex[:12]}"
    payload = {"classifier": telemetry}
    status_val = "SUCCESS" if str(telemetry.get("status") or "").lower() == "completed" else "FAILED"
    ins_sql = f"""
    INSERT INTO {table_ref} (
      pipeline_run_id, mode, status, started_at, completed_at, error_message,
      workflow_execution_id, execution_type, telemetry_json
    )
    VALUES (
      @pipeline_run_id, 'classifier_only', @status, TIMESTAMP(@started_at), TIMESTAMP(@completed_at),
      NULLIF(@error_message, ''), NULLIF(@wf_id, ''), @exec_type, PARSE_JSON(@telemetry_json)
    )
    """
    t0 = time.perf_counter()
    job = target_client.query(
        ins_sql,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("pipeline_run_id", "STRING", standalone_run_id),
                bigquery.ScalarQueryParameter("status", "STRING", status_val),
                bigquery.ScalarQueryParameter("started_at", "STRING", telemetry.get("started_at_utc")),
                bigquery.ScalarQueryParameter("completed_at", "STRING", telemetry.get("completed_at_utc")),
                bigquery.ScalarQueryParameter("error_message", "STRING", str(telemetry.get("error") or "")),
                bigquery.ScalarQueryParameter("wf_id", "STRING", workflow_execution_id or ""),
                bigquery.ScalarQueryParameter("exec_type", "STRING", execution_type or "manual_classifier"),
                bigquery.ScalarQueryParameter("telemetry_json", "STRING", json.dumps(payload)),
            ]
        ),
    )
    job.result()
    _record_bq_job(job, bq_stats, t0)
    return standalone_run_id


_SOCIAL_HINT_DISCLOSURE_RE = re.compile(
    r"(?i)(?:^|\n|\(|\[|\.\s+|!\s+)(?:"
    r"brought\s+to\s+you\s+(?:in\s+(?:partnership|collaboration)\s+with|by)"
    r"|sponsored\s+by"
    r"|presented\s+by"
    r"|paid\s+partnership(?:\s+with)?"
    r"|in\s+partnership\s+with"
    r"|in\s+collaboration\s+with"
    r"|in\s+association\s+with"
    r"|this\s+(?:post|article|story|series|feature|video|episode)\s+(?:is|was)\s+"
    r"(?:brought\s+to\s+you\s+(?:in\s+(?:partnership|collaboration)\s+with|by)|"
    r"(?:produced|created|written|published|sponsored|presented)\s+(?:in\s+(?:partnership|collaboration)\s+with|by))"
    r")\s+(?:the\s+)?([^\n\r\)\]]{2,90})"
)

_PUB_HINT_DOMAINS = (
    "straitstimes.com",
    "channelnewsasia.com",
    "mothership.sg",
    "asiaone.com",
    "mustsharenews.com",
    "businesstimes.com.sg",
    "ricemedia.co",
    "vulcanpost.com",
    "8days.sg",
)


def _extract_huginn_social_url_hints(
    client: bigquery.Client,
    project: str,
    bq_stats: dict[str, int] | None = None,
) -> dict[str, list[str]]:
    """Read-only lookup from `huginn_social_monitoring.mastertable_posts` for explicit social sponsor cues."""
    sql = f"""
    SELECT caption, media_urls
    FROM `{project}.huginn_social_monitoring.mastertable_posts`
    WHERE COALESCE(SAFE_CAST(post_time AS TIMESTAMP), SAFE_CAST(discovered_at AS TIMESTAMP)) >= {RETENTION_CUTOFF_UTC_SQL}
      AND REGEXP_CONTAINS(LOWER(COALESCE(caption, '')), r'(brought to you|in partnership with|in collaboration with|sponsored by|presented by|paid partnership)')
      AND (REGEXP_CONTAINS(COALESCE(media_urls, ''), r'https?://') OR REGEXP_CONTAINS(COALESCE(caption, ''), r'https?://'))
    """
    try:
        df_posts = _query_to_df(client, sql, bq_stats=bq_stats)
    except Exception as exc:
        logger.debug("Skipping optional Huginn social URL hints query: %s", exc)
        return {}

    social_hints: dict[str, list[str]] = {}
    for _, row in df_posts.iterrows():
        cap = str(row.get("caption") or "")
        med = str(row.get("media_urls") or "")
        m = _SOCIAL_HINT_DISCLOSURE_RE.search(cap)
        if not m:
            continue
        raw_sp = re.split(r"\.\s+(?:Read|Find|Learn|Click|More|Watch|See)\b|[!?]", m.group(1).strip(), maxsplit=1)[0]
        if "(" in raw_sp and ")" not in raw_sp:
            raw_sp = raw_sp.split("(", 1)[0].strip()
        raw_sp = raw_sp.lstrip("@").strip(" \t\r\n.,;:!?'\"()[]")
        if len(raw_sp) < 2 or len(raw_sp) > 90:
            continue
        for u in re.findall(r"https?://[^\s,\)\]>\"'\\]+", f"{med} {cap}"):
            c_url = canonicalize_url(u)
            if not c_url:
                continue
            host = (c_url.split("/")[2] if len(c_url.split("/")) > 2 else "").lower()
            if host.startswith(("static.", "img.", "cdn.")):
                continue
            if any(host == d or host.endswith("." + d) for d in _PUB_HINT_DOMAINS):
                social_hints.setdefault(c_url, [])
                if raw_sp.lower() not in {x.lower() for x in social_hints[c_url]}:
                    social_hints[c_url].append(raw_sp)
                break
    return social_hints


def fetch_url_sponsor_hints(
    client: bigquery.Client,
    project: str,
    dataset: str,
    bq_stats: dict[str, int] | None = None,
) -> dict[str, list[str]]:
    """Build canonical article URL -> verified/raw sponsor map from BIM articles and Huginn social links."""
    sql = f"""
    SELECT
      s.content_url,
      s.sponsors_raw,
      ARRAY(
        SELECT DISTINCT io.normalized_sponsor
        FROM `{project}.{dataset}.industry_output` io
        WHERE io.record_id = s.record_id
          AND io.normalized_sponsor IS NOT NULL
          AND TRIM(io.normalized_sponsor) != ''
          AND NOT STARTS_WITH(io.normalized_sponsor, 'Missing (')
          AND (io.review_flag = 'No Review' OR LOWER(IFNULL(io.method, '')) LIKE 'human_review%')
      ) AS resolved_names
    FROM `{project}.{dataset}.sponsors` s
    WHERE s.published_at >= {RETENTION_CUTOFF_UTC_SQL}
      AND 'telegram' NOT IN UNNEST(IFNULL(s.source_platform, CAST([] AS ARRAY<STRING>)))
      AND s.content_url IS NOT NULL
      AND s.deleted_at IS NULL
    """
    hints: dict[str, list[str]] = {}
    try:
        df = _query_to_df(client, sql, bq_stats=bq_stats)
        for _, row in df.iterrows():
            c_url = canonicalize_url(str(row.get("content_url") or ""))
            sp_list = _norm_str_list(row.get("resolved_names")) or _norm_str_list(row.get("sponsors_raw"))
            if c_url and sp_list:
                hints[c_url] = sp_list
    except Exception as exc:
        logger.warning("Skipping canonical URL sponsor hints query: %s", exc)

    # Merge read-only Huginn social-to-article disclosure hints for entries absent from BIM sponsors
    for c_url, sp_list in _extract_huginn_social_url_hints(client, project, bq_stats=bq_stats).items():
        if c_url not in hints and sp_list:
            hints[c_url] = sp_list
    return hints


def fetch_authoritative_dictionary(
    client: bigquery.Client,
    project: str,
    dataset: str,
    table: str,
    bq_stats: dict[str, int] | None = None,
) -> pd.DataFrame:
    sql = f"SELECT * FROM `{project}.{dataset}.{table}`"
    df = _query_to_df(client, sql, bq_stats=bq_stats)
    if df.empty:
        raise RuntimeError(f"Authoritative dictionary table {project}.{dataset}.{table} is empty.")
    return df


def fetch_target_sponsors(
    client: bigquery.Client,
    project: str,
    dataset: str,
    output_table: str,
    only_unclassified: bool,
    record_ids: list[str] | None,
    start_date: str | None,
    end_date: str | None,
    row_limit: int | None,
    bq_stats: dict[str, int] | None = None,
) -> pd.DataFrame:
    filters = [
        f"s.published_at >= {RETENTION_CUTOFF_UTC_SQL}",
        "s.deleted_at IS NULL",
    ]
    params: list[bigquery.ScalarQueryParameter | bigquery.ArrayQueryParameter] = []

    if only_unclassified and not record_ids:
        filters.append(
            """(
              io_agg.record_id IS NULL
              OR (
                s.scraped_at > io_agg.max_processed_at
                AND (s.review_status IS NULL OR s.review_status != 'Completed')
              )
            )"""
        )
    if record_ids:
        filters.append("s.record_id IN UNNEST(@record_ids)")
        params.append(bigquery.ArrayQueryParameter("record_ids", "STRING", record_ids))
    if start_date:
        filters.append("DATE(s.published_at, 'Asia/Singapore') >= @start_date")
        params.append(bigquery.ScalarQueryParameter("start_date", "DATE", start_date))
    if end_date:
        filters.append("DATE(s.published_at, 'Asia/Singapore') <= @end_date")
        params.append(bigquery.ScalarQueryParameter("end_date", "DATE", end_date))

    limit_clause = f"LIMIT {int(row_limit)}" if row_limit and row_limit > 0 else ""
    where_sql = " AND ".join(filters)

    sql = f"""
    WITH io_agg AS (
      SELECT
        record_id,
        MAX(processed_at) AS max_processed_at,
        ARRAY_AGG(IFNULL(method, '') ORDER BY output_id) AS prev_methods,
        ARRAY_AGG(IFNULL(resolved_sponsor_id, '') ORDER BY output_id) AS prev_sponsor_ids,
        ARRAY_AGG(IFNULL(normalized_sponsor, '') ORDER BY output_id) AS prev_normalized_sponsors
      FROM `{project}.{dataset}.{output_table}`
      GROUP BY record_id
    )
    SELECT
      s.record_id,
      s.title,
      s.content_text,
      s.content_url,
      s.sponsors_raw,
      s.publisher,
      s.published_at,
      s.meta_details.page_name AS page_name,
      (io_agg.record_id IS NULL) AS _is_unclassified,
      io_agg.prev_methods AS _prev_methods,
      io_agg.prev_sponsor_ids AS _prev_sponsor_ids,
      io_agg.prev_normalized_sponsors AS _prev_normalized_sponsors,
      IFNULL(s.review_status = 'Pending', FALSE) AS _has_pending_review,
      IFNULL(s.sponsors_raw, CAST([] AS ARRAY<STRING>)) AS _pending_sponsors_raw
    FROM `{project}.{dataset}.sponsors` s
    LEFT JOIN io_agg ON s.record_id = io_agg.record_id
    WHERE {where_sql}
    ORDER BY s.published_at DESC, s.record_id ASC
    {limit_clause}
    """
    cfg = bigquery.QueryJobConfig(query_parameters=params) if params else None
    return _query_to_df(client, sql, job_config=cfg, bq_stats=bq_stats)


def _norm_str_list(val) -> list[str]:
    if val is None:
        return []
    if hasattr(val, "tolist"):
        val = val.tolist()
    if not isinstance(val, (list, tuple)):
        return []
    return [str(x).strip() for x in val if x is not None and str(x).strip()]


def _has_attribution_changed(row: pd.Series, matcher: BIMV22Matcher) -> bool:
    """Return True if a previously classified record's sponsor attribution changed meaningfully."""
    if bool(row.get("_is_unclassified", True)):
        return True

    cur_raw = _norm_str_list(row.get("sponsors_raw"))
    if bool(row.get("_has_pending_review", False)):
        pending_raw = _norm_str_list(row.get("_pending_sponsors_raw"))
        return [clean_safe_exact(x) for x in cur_raw] != [clean_safe_exact(x) for x in pending_raw]

    prev_methods = _norm_str_list(row.get("_prev_methods"))
    prev_missing = bool(prev_methods) and all(
        m.startswith("Missing ") or m == "blank_sponsor" for m in prev_methods
    )
    if prev_missing:
        return len(cur_raw) > 0
    if not cur_raw:
        return True

    prev_ids = set(_norm_str_list(row.get("_prev_sponsor_ids")))
    prev_norms = _norm_str_list(row.get("_prev_normalized_sponsors"))
    prev_norm_clean = [clean_safe_exact(n) for n in prev_norms]

    parts: list[str] = []
    for raw in cur_raw:
        sanitized = matcher._sanitize_raw_label(raw)
        if not sanitized:
            continue
        parts.extend(matcher._split_known_compound_labels(sanitized))
    if not parts:
        return True

    det_ids: set[str] = set()
    all_det_matched = True
    haystack = f"{BIMV22Matcher._safe_str(row.get('title'))} {BIMV22Matcher._safe_str(row.get('content_text'))}".lower()

    for part in parts:
        k1 = clean_safe_exact(part)
        if k1 in matcher.resolved_contextual_rules:
            rule = matcher.resolved_contextual_rules[k1]
            if any(kw in f"{haystack} {k1}" for kw in rule["context_keywords"]) or rule["sponsor_id"] in prev_ids:
                det_ids.add(rule["sponsor_id"])
            else:
                all_det_matched = False
            continue
        exact_id = matcher.exact_index.get(k1)
        if exact_id:
            det_ids.add(exact_id)
            continue
        kc = re.sub(r"\s+", "", k1)
        compact_id = matcher.compact_index.get(kc) if len(kc) >= 6 else None
        if compact_id:
            det_ids.add(compact_id)
            continue
        stripped_sids = matcher.stripped_index.get(strip_corp_and_country(part), [])
        if len(stripped_sids) == 1:
            det_ids.add(stripped_sids[0])
            continue
        prev_stripped = [sid for sid in stripped_sids if sid in prev_ids]
        if len(prev_stripped) == 1:
            det_ids.add(prev_stripped[0])
            continue
        all_det_matched = False

    if all_det_matched and det_ids:
        return det_ids != prev_ids

    if prev_ids and det_ids and not det_ids.issubset(prev_ids):
        return True

    # Fallback token overlap (or >=3 char prefix match e.g. PCF40 -> PCF) against previous sponsor names & aliases
    ref_tokens: set[str] = set()
    for nc in prev_norm_clean:
        ref_tokens.update(tok for tok in nc.split() if len(tok) >= 3)
    for k_exact, sid in matcher.exact_index.items():
        if sid in prev_ids:
            ref_tokens.update(tok for tok in k_exact.split() if len(tok) >= 2)

    for part in parts:
        pc = clean_safe_exact(part)
        part_tokens = {tok for tok in pc.split() if len(tok) >= 2}
        if not part_tokens:
            return True
        if part_tokens & ref_tokens:
            continue
        prefix_hit = any(
            (tok.startswith(rtok) or rtok.startswith(tok))
            for tok in part_tokens
            for rtok in ref_tokens
            if min(len(tok), len(rtok)) >= 3
        )
        if not prefix_hit:
            return True

    return False


def filter_reclassification_candidates(df: pd.DataFrame, matcher: BIMV22Matcher) -> pd.DataFrame:
    """Keep unclassified rows and previously classified rows whose attribution changed."""
    if df.empty or "_is_unclassified" not in df.columns:
        return df
    mask = df.apply(lambda row: _has_attribution_changed(row, matcher), axis=1)
    return df.loc[mask].copy()


def merge_industry_output_atomic(
    client: bigquery.Client,
    df: pd.DataFrame,
    project: str,
    dataset: str,
    output_table: str,
    bq_stats: dict[str, int] | None = None,
) -> None:
    if df.empty:
        return
    upload_df = df[INDUSTRY_OUTPUT_COLUMNS].copy()
    upload_df["processed_at"] = pd.to_datetime(upload_df["processed_at"], utc=True)
    target_rids = upload_df["record_id"].astype(str).unique().tolist()

    stage_table = f"{project}.{dataset}._stage_v22_{uuid.uuid4().hex[:8]}"
    schema = [
        bigquery.SchemaField("output_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("record_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("resolved_sponsor_id", "STRING"),
        bigquery.SchemaField("normalized_sponsor", "STRING"),
        bigquery.SchemaField("final_industry", "STRING"),
        bigquery.SchemaField("confidence_score", "FLOAT"),
        bigquery.SchemaField("review_flag", "STRING"),
        bigquery.SchemaField("method", "STRING"),
        bigquery.SchemaField("processed_at", "TIMESTAMP", mode="REQUIRED"),
    ]
    load_job = client.load_table_from_dataframe(
        upload_df,
        stage_table,
        job_config=bigquery.LoadJobConfig(
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            schema=schema,
        ),
    )
    load_job.result()

    try:
        tx_sql = f"""
        BEGIN TRANSACTION;
        DELETE FROM `{project}.{dataset}.{output_table}`
        WHERE record_id IN UNNEST(@target_rids);

        INSERT INTO `{project}.{dataset}.{output_table}`
        (output_id, record_id, resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, review_flag, method, processed_at)
        SELECT
          output_id, record_id, resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, review_flag, method, processed_at
        FROM `{stage_table}`;
        COMMIT TRANSACTION;
        """
        cfg = bigquery.QueryJobConfig(
            query_parameters=[bigquery.ArrayQueryParameter("target_rids", "STRING", target_rids)]
        )
        t0 = time.perf_counter()
        tx_job = client.query(tx_sql, job_config=cfg)
        tx_job.result()
        _record_bq_job(tx_job, bq_stats, t0)
    finally:
        try:
            client.delete_table(stage_table, not_found_ok=True)
        except Exception as del_err:
            logger.warning("Could not delete temporary staging table %s: %s", stage_table, del_err)


def route_review_items_to_dashboard_review(
    client: bigquery.Client,
    target_rids: list[str],
    project: str,
    dataset: str,
    output_table: str,
    bq_stats: dict[str, int] | None = None,
) -> int:
    """Route flagged classification rows directly into sponsors.review_status."""
    if not target_rids:
        return 0
    unique_rids = list(dict.fromkeys(target_rids))
    update_sql = f"""
    UPDATE `{project}.{dataset}.sponsors` AS s
    SET review_status = 'Pending'
    WHERE s.record_id IN UNNEST(@target_rids)
      AND s.deleted_at IS NULL
      AND (s.review_status IS NULL OR s.review_status != 'Completed')
      AND EXISTS (
        SELECT 1 FROM `{project}.{dataset}.{output_table}` io
        WHERE io.record_id = s.record_id
          AND io.review_flag IN ('Resolve', 'Needs Check', 'Check')
      )
    """
    cfg = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ArrayQueryParameter("target_rids", "STRING", unique_rids)]
    )
    t0_upd = time.perf_counter()
    job = client.query(update_sql, job_config=cfg)
    job.result()
    _record_bq_job(job, bq_stats, t0_upd)
    return int(job.num_dml_affected_rows or 0)


def main() -> int:
    gac = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if gac and not os.path.exists(gac):
        os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

    args = parse_args()
    only_unclassified = False if args.all_records else args.only_unclassified
    record_ids = [r.strip() for r in args.record_ids.split(",") if r.strip()] if args.record_ids else None
    start_date = args.start_date.strip() or None
    end_date = args.end_date.strip() or None
    row_limit = args.limit if args.limit > 0 else None
    exec_type = _infer_classifier_execution_type(args)

    started_at = datetime.now(timezone.utc)
    t_start = time.perf_counter()
    bq_stats = _new_bq_stats()

    logger.info("=" * 60)
    logger.info("Starting BIM V2.2 Industry Classifier Pipeline (engine=BIMV22Matcher)")
    logger.info("Project: %s | Dataset: %s | Dict: %s -> Out: %s", args.gcp_project, args.dataset, args.dict_table, args.output_table)
    logger.info(
        "only_unclassified=%s | dry_run=%s | pipeline_run_id=%s | workflow_execution_id=%s | execution_type=%s",
        only_unclassified,
        args.dry_run,
        args.pipeline_run_id or "-",
        args.workflow_execution_id or "-",
        exec_type,
    )
    logger.info("=" * 60)

    client = _bq_client(project_id=args.gcp_project)
    dict_fp = {"count": 0, "sha256": ""}
    raw_fetched = 0
    skipped_unchanged = 0
    processed_count = 0
    out_df = pd.DataFrame()
    no_rev = 0
    rev_rows = 0
    rev_groups = 0
    routed = 0
    summary = {"method_counts": {}, "unexpected_legacy_methods": [], "by_publisher": {}}
    matcher: BIMV22Matcher | None = None
    status = "completed"
    error_msg: str | None = None

    try:
        dict_df = fetch_authoritative_dictionary(
            client, args.gcp_project, args.dataset, args.dict_table, bq_stats=bq_stats
        )
        dict_fp = compute_dictionary_fingerprint(dict_df)
        logger.info(
            "Loaded %d dictionary entries (sha256=%s) from %s.%s.%s",
            dict_fp["count"],
            dict_fp["sha256"][:12],
            args.gcp_project,
            args.dataset,
            args.dict_table,
        )

        content_df = fetch_target_sponsors(
            client=client,
            project=args.gcp_project,
            dataset=args.dataset,
            output_table=args.output_table,
            only_unclassified=only_unclassified,
            record_ids=record_ids,
            start_date=start_date,
            end_date=end_date,
            row_limit=row_limit,
            bq_stats=bq_stats,
        )
        url_hints = fetch_url_sponsor_hints(client, args.gcp_project, args.dataset, bq_stats=bq_stats)
        raw_fetched = len(content_df)
        matcher = BIMV22Matcher(dict_df, enable_gemini=True, url_sponsor_hints=url_hints)

        if not content_df.empty and only_unclassified and not record_ids:
            content_df = filter_reclassification_candidates(content_df, matcher)
            skipped_unchanged = raw_fetched - len(content_df)
            if skipped_unchanged:
                logger.info("Skipped %d previously classified records with unchanged attribution.", skipped_unchanged)

        if content_df.empty:
            logger.info("No unclassified or attribution-changed 2026+ records found. Pipeline completed successfully.")
        else:
            processed_count = len(content_df)
            logger.info("Processing %d retained content records for V2.2 classification.", processed_count)
            t0 = time.perf_counter()
            out_df = build_v2_2_industry_output(content_df, matcher)
            elapsed = time.perf_counter() - t0

            no_rev = int((out_df["review_flag"] == "No Review").sum()) if not out_df.empty else 0
            rev_rows = len(out_df) - no_rev
            rev_groups = int(out_df.loc[out_df["review_flag"] != "No Review", "_review_group_key"].nunique()) if rev_rows else 0
            summary = summarize_classifier_output(out_df, content_df)
            if summary["unexpected_legacy_methods"]:
                logger.warning(
                    "Unexpected legacy classification methods detected: %s",
                    summary["unexpected_legacy_methods"],
                )

            logger.info(
                "BIM V2.2 completed in %.2fs: %d rows (%d No Review, %d Review across %d groups)",
                elapsed,
                len(out_df),
                no_rev,
                rev_rows,
                rev_groups,
            )
            logger.info("Gemini & Grounding Usage Stats: %s", json.dumps(matcher.usage_stats))

            if args.dry_run:
                local_out = PROJECT_ROOT / "output" / f"v2_2_dryrun_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
                local_out.parent.mkdir(parents=True, exist_ok=True)
                out_df.to_csv(local_out, index=False, encoding="utf-8")
                logger.info("DRY RUN enabled; saved to %s", local_out)
            else:
                merge_industry_output_atomic(
                    client, out_df, args.gcp_project, args.dataset, args.output_table, bq_stats=bq_stats
                )
                logger.info("Atomically merged %d V2.2 rows into %s.%s.%s", len(out_df), args.gcp_project, args.dataset, args.output_table)
                target_rids = out_df["record_id"].astype(str).unique().tolist()
                routed = route_review_items_to_dashboard_review(
                    client, target_rids, args.gcp_project, args.dataset, args.output_table, bq_stats=bq_stats
                )
                logger.info("Routed %d flagged review items directly into review queue", routed)
    except Exception as exc:
        status = "failed"
        error_msg = str(exc)
        logger.error("Classifier pipeline failed: %s", exc, exc_info=True)
    finally:
        completed_at = datetime.now(timezone.utc)
        elapsed_total = time.perf_counter() - t_start
        telemetry = {
            "engine": "BIMV22Matcher",
            "image_digest": os.getenv("BIM_IMAGE_DIGEST", "").strip() or None,
            "gemini_model": getattr(matcher, "gemini_model", "gemini-2.5-flash") if matcher else os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            "dry_run": bool(args.dry_run),
            "only_unclassified": bool(only_unclassified),
            "status": status,
            "started_at_utc": started_at.isoformat(),
            "completed_at_utc": completed_at.isoformat(),
            "duration_s": round(elapsed_total, 2),
            "dictionary": dict_fp,
            "records": {
                "fetched": raw_fetched,
                "skipped_unchanged": skipped_unchanged,
                "processed": processed_count,
                "output_rows": int(len(out_df)),
                "no_review": no_rev,
                "review_flagged": rev_rows,
                "review_groups": rev_groups,
                "routed_to_dashboard_review": routed,
            },
            "method_counts": summary["method_counts"],
            "unexpected_legacy_methods": summary["unexpected_legacy_methods"],
            "by_publisher": summary["by_publisher"],
            "review_reason_breakdown": summary.get("review_reason_breakdown", {}),
            "gemini_usage": dict(matcher.usage_stats) if matcher else {},
            "bigquery": dict(bq_stats),
            "error": error_msg,
        }
        logger.info("Classifier Telemetry Summary: %s", json.dumps(telemetry))
        if not args.dry_run:
            try:
                written_run_id = record_classifier_telemetry(
                    client=client,
                    project=args.gcp_project,
                    dataset=args.dataset,
                    telemetry=telemetry,
                    pipeline_run_id=args.pipeline_run_id.strip(),
                    workflow_execution_id=args.workflow_execution_id.strip(),
                    execution_type=exec_type,
                    bq_stats=bq_stats,
                )
                logger.info("Recorded classifier telemetry on ingestion_runs.run_id=%s", written_run_id)
            except Exception as tel_exc:
                logger.warning("Failed to record classifier telemetry in BigQuery: %s", tel_exc)

    return 1 if status != "completed" else 0


if __name__ == "__main__":
    sys.exit(main())
