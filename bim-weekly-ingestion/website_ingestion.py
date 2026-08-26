"""Website Apify tasks ingestion, validation, half-open interval filtering, and deduplication."""

from __future__ import annotations

import concurrent.futures
import hashlib
from datetime import datetime, timezone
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


def process_website_item(
    item: Dict[str, Any],
    default_publisher: str,
    website_start: datetime,
    website_end: datetime,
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

    # Enforce strict half-open interval: website_start <= published_at < website_end
    if not (website_start <= published_at_dt < website_end):
        return None, "outside_window"

    published_at_iso = published_at_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    published_end_iso = to_utc_iso(item.get("published_end"))
    scraped_at_iso = to_utc_iso(item.get("scraped_at")) or datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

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
    website_start: datetime,
    website_end: datetime,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Ingest a single website publisher task using temporary run inputs."""
    print(f"--- Starting Website Task: {publisher} (Task ID: {task_id}) ---")
    publisher_stats = {
        "retrieved": 0,
        "inside_window": 0,
        "in_batch_duplicates_removed": 0,
        "failed_reason": None,
        "status": "PENDING",
        "task_id": task_id,
    }
    kept_records: List[Dict[str, Any]] = []

    try:
        items, run_meta = apify_client.run_task_and_get_dataset(
            publisher_name=publisher,
            task_id=task_id,
            window_start=website_start,
            window_end=website_end,
        )

        publisher_stats["retrieved"] = len(items)
        publisher_stats["status"] = "SUCCESS"

        task_dedup: Dict[str, Dict[str, Any]] = {}
        in_batch_dups = 0

        for item in items:
            record, reason = process_website_item(
                item,
                default_publisher=publisher,
                website_start=website_start,
                website_end=website_end,
            )
            if record:
                rec_id = record["record_id"]
                if rec_id in task_dedup:
                    in_batch_dups += 1
                task_dedup[rec_id] = record

        kept_records = list(task_dedup.values())
        publisher_stats["inside_window"] = len(kept_records)
        publisher_stats["in_batch_duplicates_removed"] = in_batch_dups

        print(
            f"[{publisher}] Finished Task ID {task_id} -> Retrieved: {len(items)}, "
            f"In-Batch Dups Removed: {in_batch_dups}, Inside Window: {len(kept_records)}"
        )

    except Exception as exc:
        print(f"ERROR: Website task for {publisher} failed: {exc}")
        publisher_stats["status"] = "FAILED"
        publisher_stats["failed_reason"] = str(exc)

    return publisher, kept_records, publisher_stats


def run_website_ingestion(
    apify_client: ApifyClient,
    website_start: datetime,
    website_end: datetime,
    max_workers: int = 9,
) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Execute all 9 website tasks concurrently, filter datasets by exact date window, and return formatted records."""
    all_records: List[Dict[str, Any]] = []
    stats: Dict[str, Dict[str, Any]] = {}

    print(f"\nExecuting {len(WEBSITE_TASKS)} website tasks concurrently (max_workers={max_workers})...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                _ingest_single_website_publisher,
                publisher,
                task_id,
                apify_client,
                website_start,
                website_end,
            ): publisher
            for publisher, task_id in WEBSITE_TASKS.items()
        }

        for future in concurrent.futures.as_completed(futures):
            publisher, kept_records, publisher_stats = future.result()
            stats[publisher] = publisher_stats
            all_records.extend(kept_records)

    # Global deduplication across publishers if any duplicate record_ids occur
    deduped: Dict[str, Dict[str, Any]] = {}
    for rec in all_records:
        rec_id = rec["record_id"]
        if rec_id not in deduped or (rec["scraped_at"] or "") > (
            deduped[rec_id]["scraped_at"] or ""
        ):
            deduped[rec_id] = rec

    return list(deduped.values()), stats
