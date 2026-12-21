"""Website Apify tasks ingestion pipeline with bounded concurrency and schema validation."""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Tuple

from apify_client import ApifyClient
from config import (
    SPONSORS_COLUMNS,
    WEBSITE_TASKS,
    canonical_publisher,
    clean_string,
    normalize_sponsors_raw,
    parse_timestamp,
    to_utc_iso,
)


def stable_website_record_id(publisher: str, content_url: str | None, published_at: str | None) -> str:
    """Generate stable record_id if missing in website scraper output."""
    identity = f"web:{publisher}:{content_url or ''}:{published_at or ''}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    numeric_id = int(digest, 16) % 10**16
    return f"web_{numeric_id:016d}"


def build_website_run_input(
    saved_input: dict[str, Any],
    window_start: date,
    window_end: date,
) -> dict[str, Any]:
    """Preserve saved task configuration and inject customData date overrides.

    windowStart = "YYYY-MM-DD" (Monday)
    windowEnd   = "YYYY-MM-DD" (Sunday)
    """
    run_input = copy.deepcopy(saved_input or {})
    custom_data = run_input.setdefault("customData", {})
    if not isinstance(custom_data, dict):
        custom_data = {}
        run_input["customData"] = custom_data

    custom_data["windowStart"] = window_start.isoformat()
    custom_data["windowEnd"] = window_end.isoformat()
    return run_input


def process_website_item(
    item: Dict[str, Any],
    default_publisher: str,
    window_start: datetime | date,
    window_end: datetime | date,
) -> Tuple[Dict[str, Any] | None, str | None]:
    """Validate and format a single website record from Apify dataset.

    Returns:
        (record, None) if valid and within window.
        (None, reason) if skipped or filtered out.
    """
    raw_pub = clean_string(item.get("publisher")) or default_publisher
    publisher = canonical_publisher(raw_pub) or default_publisher

    # Parse published_at
    published_at_dt = parse_timestamp(item.get("published_at"))
    if not published_at_dt:
        return None, "missing_published_at"

    # Verify published_at falls within exclusive window: window_start <= published_at < window_end
    if isinstance(window_start, datetime) and isinstance(window_end, datetime):
        if not (window_start <= published_at_dt < window_end):
            return None, "outside_window"
    else:
        published_at_date = published_at_dt.date()
        if not (window_start <= published_at_date <= window_end):
            return None, "outside_window"

    published_at_iso = published_at_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    published_end_iso = to_utc_iso(item.get("published_end"))
    scraped_at_iso = (
        to_utc_iso(item.get("scraped_at"))
        or datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )

    content_url = clean_string(item.get("content_url"))
    record_id = clean_string(item.get("record_id"))
    if not record_id:
        record_id = stable_website_record_id(publisher, content_url, published_at_iso)

    raw_media = item.get("media_urls")
    media_urls: List[str] = []
    seen_media: set[str] = set()
    if isinstance(raw_media, list):
        for url_val in raw_media:
            u = clean_string(url_val)
            if u and u.startswith(("http://", "https://")) and u not in seen_media:
                seen_media.add(u)
                media_urls.append(u)

    src_platform = item.get("source_platform")
    if isinstance(src_platform, list):
        source_platform = [clean_string(p) for p in src_platform if clean_string(p)]
    else:
        sp = clean_string(src_platform) or "website"
        source_platform = [sp]

    record = {
        "record_id": record_id,
        "source_platform": source_platform,
        "content_type": clean_string(item.get("content_type")) or "article",
        "publisher": publisher,
        "content_url": content_url,
        "title": clean_string(item.get("title")),
        "content_text": clean_string(item.get("content_text")),
        "published_at": published_at_iso,
        "published_end": published_end_iso,
        "sponsors_raw": normalize_sponsors_raw(item.get("sponsors_raw")),
        "media_urls": media_urls,
        "scraped_at": scraped_at_iso,
    }

    if list(record.keys()) != SPONSORS_COLUMNS:
        return None, "invalid_columns"

    return record, None


def _ingest_single_website_publisher(
    publisher: str,
    task_id: str,
    apify_client: ApifyClient,
    window_start: datetime | date,
    window_end: datetime | date,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Ingest a single website publisher task using dynamic overrides."""
    print(f"--- Starting Website Task: {publisher} (Task ID: {task_id}) ---")
    publisher_stats = {
        "raw": 0,
        "valid": 0,
        "incoming_duplicates": 0,
        "skipped": 0,
        "status": "PENDING",
        "task_id": task_id,
        "apify_run_id": None,
        "apify_dataset_id": None,
        "error": None,
    }
    kept_records: List[Dict[str, Any]] = []

    try:
        task_info = apify_client.get_task(task_id)
        saved_input = task_info.get("input", {})
        win_start_date = window_start.date() if isinstance(window_start, datetime) else window_start
        win_end_date = window_end.date() if isinstance(window_end, datetime) else window_end
        run_input = build_website_run_input(saved_input, win_start_date, win_end_date)

        items, run_meta = apify_client.run_task_and_get_dataset(
            publisher_name=publisher,
            task_id=task_id,
            run_input=run_input,
        )

        publisher_stats["raw"] = len(items)
        publisher_stats["apify_run_id"] = run_meta.get("apify_run_id")
        publisher_stats["apify_dataset_id"] = run_meta.get("apify_dataset_id")
        publisher_stats["apify_actor_id"] = run_meta.get("apify_actor_id")
        publisher_stats["apify_status"] = run_meta.get("apify_status")
        publisher_stats["usage_usd"] = run_meta.get("usage_usd")
        publisher_stats["duration_s"] = run_meta.get("duration_s")
        publisher_stats["status"] = "SUCCESS"

        task_dedup: Dict[str, Dict[str, Any]] = {}
        in_batch_dups = 0
        skipped = 0
        invalid_dates = 0
        outside_window = 0

        for item in items:
            record, reason = process_website_item(
                item,
                default_publisher=publisher,
                window_start=window_start,
                window_end=window_end,
            )
            if record:
                rec_id = record["record_id"]
                if rec_id in task_dedup:
                    in_batch_dups += 1
                task_dedup[rec_id] = record
            else:
                skipped += 1
                if reason == "missing_published_at":
                    invalid_dates += 1
                elif reason == "outside_window":
                    outside_window += 1

        from ingestion_stats import evaluate_sponsor_extraction_quality

        kept_records = list(task_dedup.values())
        quality = evaluate_sponsor_extraction_quality(kept_records)
        publisher_stats["valid"] = len(kept_records)
        publisher_stats["parsed_items"] = len(kept_records) + in_batch_dups + outside_window
        publisher_stats["incoming_duplicates"] = in_batch_dups
        publisher_stats["skipped"] = skipped
        publisher_stats["invalid_dates"] = invalid_dates
        publisher_stats["outside_window"] = outside_window
        publisher_stats.update(quality)
        publisher_stats["_records"] = kept_records

        print(
            f"[{publisher}] Finished Task ID {task_id} -> Raw: {len(items)}, "
            f"Valid: {len(kept_records)}, In-Batch Dups: {in_batch_dups}, Skipped: {skipped}"
        )

    except Exception as exc:
        print(f"ERROR: Website task for {publisher} failed: {exc}")
        publisher_stats["status"] = "FAILED"
        publisher_stats["error"] = str(exc)

    return publisher, kept_records, publisher_stats


def run_website_pipeline(
    apify_client: ApifyClient,
    window_start: datetime | date,
    window_end: datetime | date,
    max_workers: int = 3,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Execute all 9 website tasks concurrently, validate datasets, and return formatted records."""
    all_records: List[Dict[str, Any]] = []
    publisher_results: Dict[str, Dict[str, Any]] = {}

    print(
        f"\nExecuting {len(WEBSITE_TASKS)} website tasks concurrently "
        f"(max_workers={max_workers}, window={window_start.isoformat()} -> {window_end.isoformat()})..."
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                _ingest_single_website_publisher,
                publisher,
                task_id,
                apify_client,
                window_start,
                window_end,
            ): publisher
            for publisher, task_id in WEBSITE_TASKS.items()
        }

        for future in concurrent.futures.as_completed(futures):
            publisher, kept_records, publisher_stats = future.result()
            publisher_results[publisher] = publisher_stats
            all_records.extend(kept_records)

    # Global deduplication across publishers
    deduped: Dict[str, Dict[str, Any]] = {}
    global_in_batch_dups = 0
    for rec in all_records:
        rec_id = rec["record_id"]
        if rec_id in deduped:
            global_in_batch_dups += 1
        if rec_id not in deduped or (rec["scraped_at"] or "") > (
            deduped[rec_id]["scraped_at"] or ""
        ):
            deduped[rec_id] = rec

    valid_records = list(deduped.values())

    total_raw = sum(st.get("raw", 0) for st in publisher_results.values())
    total_skipped = sum(st.get("skipped", 0) for st in publisher_results.values())
    total_incoming_dups = (
        sum(st.get("incoming_duplicates", 0) for st in publisher_results.values())
        + global_in_batch_dups
    )

    aggregated_stats = {
        "raw": total_raw,
        "valid": len(valid_records),
        "incoming_duplicates": total_incoming_dups,
        "skipped": total_skipped,
        "publishers": publisher_results,
    }

    return valid_records, aggregated_stats
