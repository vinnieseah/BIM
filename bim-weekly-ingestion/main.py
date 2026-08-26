"""CLI Entrypoint for BIM Sponsored-Content Ingestion Pipeline (Website + Meta + Telegram)."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import uuid
from datetime import date, datetime, timezone

from apify_client import ApifyClient
from bigquery_client import BQClient
from config import (
    DEFAULT_DATASET_ID,
    DEFAULT_META_TABLE,
    DEFAULT_PROJECT_ID,
    DEFAULT_SPONSORS_TABLE,
    SGT_TZ,
)
from date_windows import (
    get_meta_refresh_datetime_window,
    get_weekly_datetime_window,
)
from ingestion_stats import (
    META_BUSINESS_FIELDS,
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
    return parser.parse_args()


def to_utc_timestamp_str(dt: datetime) -> str:
    """Convert SGT or naive datetime to UTC ISO-8601 string for BigQuery TIMESTAMP."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SGT_TZ)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def main() -> int:
    args = parse_args()
    mode = args.mode
    is_dry_run = args.dry_run or mode == "dry-run"

    run_uuid = uuid.uuid4().hex[:8]
    started_at_dt = datetime.now(timezone.utc)
    started_at_iso = started_at_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    pipeline_run_id = f"run_{started_at_dt.strftime('%Y%m%d_%H%M%S')}_{run_uuid}"

    print("==================================================")
    print("BIM INGESTION PIPELINE (Website + Meta + Telegram)")
    print(f"Pipeline Run ID: {pipeline_run_id}")
    print(f"Mode:            {mode.upper()}{' (DRY-RUN)' if is_dry_run else ''}")
    print(f"Target Dataset:  {args.project}.{args.dataset}")
    print(f"Exec Date:       {args.exec_date or 'Auto (Current Monday SGT)'}")
    print(f"Started at:      {started_at_iso}")
    print("==================================================\n")

    apify = ApifyClient()
    bq = BQClient(project_id=args.project, dataset_id=args.dataset)

    # 1. Date window calculations in Asia/Singapore timezone
    exec_d = date.fromisoformat(args.exec_date) if args.exec_date else None
    reporting_start_dt, reporting_end_dt = get_weekly_datetime_window(exec_d)

    longest_active_start = bq.fetch_longest_active_meta_start(reporting_start_dt.date())
    meta_start_dt, meta_end_dt = get_meta_refresh_datetime_window(
        exec_date=exec_d,
        earliest_active_date=longest_active_start,
    )

    print(f"Reporting Window (SGT): {reporting_start_dt.isoformat()} -> {reporting_end_dt.isoformat()}")
    print(f"Meta Refresh Window(SGT): {meta_start_dt.isoformat()} -> {meta_end_dt.isoformat()}\n")

    # 2. Fetch existing raw Telegram IDs for deduplication
    existing_raw_telegram_ids = bq.fetch_existing_raw_telegram_ids()
    print(f"Fetched {len(existing_raw_telegram_ids)} existing raw Telegram post_ids from raw_ingestion.telegram_posts.\n")

    # 3. Execute tasks in parallel (Website 9 tasks, Meta 1 task, Telegram 1 task)
    website_sponsors: list[dict[str, Any]] = []
    website_stats: dict[str, Any] = {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0}

    meta_sponsors: list[dict[str, Any]] = []
    meta_records: list[dict[str, Any]] = []
    meta_stats: dict[str, Any] = {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0}

    telegram_raw_rows: list[dict[str, Any]] = []
    telegram_sponsors: list[dict[str, Any]] = []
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

        website_sponsors, website_stats = fut_web.result()
        meta_sponsors, meta_records, meta_stats = fut_meta.result()
        telegram_raw_rows, telegram_sponsors, telegram_stats, telegram_apify_meta = fut_telegram.result()

    # 4. Combine normalized sponsors rows from Website, Meta, and Telegram
    combined_sponsors_map: dict[str, dict[str, Any]] = {}
    for rec in website_sponsors + meta_sponsors + telegram_sponsors:
        rec_id = rec["record_id"]
        if rec_id not in combined_sponsors_map or (rec.get("scraped_at") or "") >= (
            combined_sponsors_map[rec_id].get("scraped_at") or ""
        ):
            combined_sponsors_map[rec_id] = rec

    final_sponsors_list = list(combined_sponsors_map.values())

    # 5. Fetch existing sponsors and meta records for classification
    print("\nFetching existing target records from BigQuery for statistics classification...")
    existing_sponsors_map = bq.fetch_existing_records_map(DEFAULT_SPONSORS_TABLE)
    existing_meta_map = bq.fetch_existing_records_map(DEFAULT_META_TABLE)

    web_added, web_updated, web_unchanged = classify_records(
        incoming_rows=website_sponsors,
        existing_rows_map=existing_sponsors_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )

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

    website_stats["added"] = web_added
    website_stats["updated"] = web_updated
    website_stats["unchanged"] = web_unchanged

    meta_stats["added"] = meta_added
    meta_stats["updated"] = meta_updated
    meta_stats["unchanged"] = meta_unchanged

    telegram_stats["added"] = tg_added
    telegram_stats["updated"] = tg_updated
    telegram_stats["unchanged"] = tg_unchanged

    # 6. Execute BigQuery MERGE multi-table transaction
    merge_status = "SUCCESS"
    error_msg = None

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
            # Reconcile Meta lifecycle state if new Meta records were successfully ingested
            if meta_stats.get("apify_run_id") and meta_stats.get("valid", 0) > 0:
                bq.reconcile_meta_lifecycle(
                    latest_apify_run_id=meta_stats["apify_run_id"],
                )
        except Exception as exc:
            merge_status = "FAILED"
            error_msg = str(exc)
            print(f"ERROR: BigQuery MERGE transaction failed: {exc}")

    # 7. Print structured summary report
    summary_report = format_ingestion_summary_report(
        website_stats=website_stats,
        meta_stats=meta_stats,
        telegram_stats=telegram_stats,
        merge_status=merge_status,
    )
    print("\n" + summary_report + "\n")

    # 8. Write ONE consolidated audit row to branded_content.ingestion_runs
    completed_at_dt = datetime.now(timezone.utc)
    completed_at_iso = completed_at_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    apify_runs_summary = {
        "website_publishers": {
            pub: {
                "task_id": st.get("task_id"),
                "apify_run_id": st.get("apify_run_id"),
                "apify_dataset_id": st.get("apify_dataset_id"),
            }
            for pub, st in website_stats.get("publishers", {}).items()
        },
        "meta": {
            "task_id": meta_stats.get("apify_task_id"),
            "apify_run_id": meta_stats.get("apify_run_id"),
            "apify_dataset_id": meta_stats.get("apify_dataset_id"),
        },
        "telegram": telegram_apify_meta,
    }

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
        "status": merge_status,
        "started_at": started_at_iso,
        "completed_at": completed_at_iso,
        "error_message": error_msg,
        "apify_runs_json": json.dumps(apify_runs_summary, ensure_ascii=False),
    }

    if not is_dry_run:
        bq.log_pipeline_run(audit_row)

    if merge_status == "FAILED":
        return 1

    print(f"Pipeline run {pipeline_run_id} finished successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
