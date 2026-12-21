"""
Telegram Ingestion & Normalization Pipeline.

Executes Apify Telegram task ONCE, performs raw deduplication and date window filtering,
normalizes in-window sponsored content into sponsors schema, and prepares raw and normalized rows
for BigQuery transactional MERGE.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Set, Tuple

from config import (
    DEFAULT_RAW_DATASET_ID,
    DEFAULT_RAW_TELEGRAM_TABLE,
    TELEGRAM_TASK_ID,
    parse_timestamp,
    to_utc_iso,
)
from normalizers.telegram_normalizer import (
    TELEGRAM_HANDLES,
    classify_sponsored,
    normalize_row,
    stable_record_id,
    telegram_post_url,
    validate_normalized_row,
)

logger = logging.getLogger(__name__)


def extract_int_val(val: Any) -> int | None:
    """Extract integer value from scalar, string, dict, or list representation."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, str):
        cleaned = re.sub(r"[^\d]", "", val)
        return int(cleaned) if cleaned else None
    if isinstance(val, dict):
        total = 0
        has_int = False
        for k, v in val.items():
            parsed_v = extract_int_val(v)
            if parsed_v is not None:
                total += parsed_v
                has_int = True
        return total if has_int else None
    if isinstance(val, list):
        total = 0
        has_int = False
        for item in val:
            parsed_v = extract_int_val(item)
            if parsed_v is not None:
                total += parsed_v
                has_int = True
        return total if has_int else None
    return None


def process_telegram_raw_and_normalized_items(
    raw_items: List[Dict[str, Any]],
    window_start: datetime,
    window_end: datetime,
    existing_raw_post_ids: Set[str],
    apify_task_id: str,
    apify_run_id: str,
    apify_dataset_id: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Process raw Telegram items into raw_ingestion rows and normalized sponsors rows."""
    now_utc_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    raw_returned = len(raw_items)
    inside_window = 0
    outside_window = 0

    seen_batch_raw_post_ids: Set[str] = set()
    raw_rows_to_stage: List[Dict[str, Any]] = []
    in_window_raw_items: List[Dict[str, Any]] = []

    batch_dups = 0
    existing_dups = 0

    for item in raw_items:
        source_name = str(item.get("source_name") or "").strip()
        message_id = item.get("id")
        source_id = item.get("source_id") or item.get("sender")

        raw_date_val = item.get("date")
        published_dt = parse_timestamp(raw_date_val)

        # Check reporting window: window_start <= published_at < window_end
        if published_dt is None or not (window_start <= published_dt < window_end):
            outside_window += 1
            continue

        inside_window += 1
        in_window_raw_items.append(item)

        raw_post_id = f"telegram_{source_id}_{message_id}"
        if raw_post_id in seen_batch_raw_post_ids:
            batch_dups += 1
            continue

        seen_batch_raw_post_ids.add(raw_post_id)

        if raw_post_id in existing_raw_post_ids:
            existing_dups += 1

        channel_handle = TELEGRAM_HANDLES.get(source_name, source_name)
        post_url = telegram_post_url(source_name, message_id)

        media_urls = []
        media_val = item.get("media_url")
        if media_val and isinstance(media_val, str) and media_val.startswith(("http://", "https://")):
            media_urls.append(media_val)

        raw_row = {
            "post_id": raw_post_id,
            "channel": channel_handle,
            "post_url": post_url,
            "message_id": extract_int_val(message_id),
            "published_at": published_dt.isoformat().replace("+00:00", "Z"),
            "text": item.get("text"),
            "views": extract_int_val(item.get("view_count") or item.get("views")),
            "forwards": extract_int_val(item.get("forwards")),
            "reactions_count": extract_int_val(item.get("reactions")),
            "media_urls": media_urls,
            "raw_data": json.dumps(item, ensure_ascii=False),
            "apify_task_id": apify_task_id,
            "apify_run_id": apify_run_id,
            "apify_dataset_id": apify_dataset_id,
            "loaded_at": now_utc_iso,
        }
        raw_rows_to_stage.append(raw_row)

    telegram_raw_duplicates = batch_dups + existing_dups
    telegram_raw_new = len([r for r in raw_rows_to_stage if r["post_id"] not in existing_raw_post_ids])

    # Normalization phase on in-window raw items
    normalized_sponsors_rows: List[Dict[str, Any]] = []
    seen_normalized_ids: Set[str] = set()
    skipped_count = 0

    for item in in_window_raw_items:
        reason = classify_sponsored(item)
        if reason is None:
            skipped_count += 1
            continue

        norm_row = normalize_row(item, reason)
        validate_normalized_row(norm_row)

        rec_id = norm_row["record_id"]
        if rec_id in seen_normalized_ids:
            continue
        seen_normalized_ids.add(rec_id)

        normalized_sponsors_rows.append(norm_row)

    from ingestion_stats import evaluate_sponsor_extraction_quality

    quality = evaluate_sponsor_extraction_quality(normalized_sponsors_rows)
    stats = {
        "raw_returned": raw_returned,
        "parsed_items": inside_window + outside_window,
        "invalid_dates": sum(1 for item in raw_items if parse_timestamp(item.get("date")) is None),
        "raw_new": telegram_raw_new,
        "raw_duplicates": telegram_raw_duplicates,
        "inside_window": inside_window,
        "outside_window": outside_window,
        "valid_normalized": len(normalized_sponsors_rows),
        "skipped": skipped_count,
        **quality,
    }

    return raw_rows_to_stage, normalized_sponsors_rows, stats


from task_adapters import build_adapted_task_input


def run_telegram_pipeline(
    apify_client: Any,
    window_start: datetime,
    window_end: datetime,
    existing_raw_post_ids: Set[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], Dict[str, str]]:
    """Execute Telegram Apify task ONCE and process raw and normalized items."""
    logger.info("Executing Telegram task %s ONCE...", TELEGRAM_TASK_ID)

    task_info = apify_client.get_task(TELEGRAM_TASK_ID)
    saved_input = task_info.get("input", {})
    run_input = build_adapted_task_input(
        task_id=TELEGRAM_TASK_ID,
        saved_input=saved_input,
        window_start=window_start,
        window_end=window_end,
    )

    raw_items, run_meta = apify_client.run_task_and_get_dataset(
        publisher_name="Telegram",
        task_id=TELEGRAM_TASK_ID,
        run_input=run_input,
    )

    run_id = run_meta.get("apify_run_id", "")
    dataset_id = run_meta.get("apify_dataset_id", "")

    logger.info("Downloaded %d raw Telegram items from dataset %s", len(raw_items), dataset_id)

    raw_rows, norm_rows, stats = process_telegram_raw_and_normalized_items(
        raw_items=raw_items,
        window_start=window_start,
        window_end=window_end,
        existing_raw_post_ids=existing_raw_post_ids,
        apify_task_id=TELEGRAM_TASK_ID,
        apify_run_id=run_id,
        apify_dataset_id=dataset_id,
    )

    apify_metadata = {
        "apify_task_id": TELEGRAM_TASK_ID,
        "apify_run_id": run_id,
        "apify_dataset_id": dataset_id,
        "apify_actor_id": run_meta.get("apify_actor_id"),
        "apify_status": run_meta.get("apify_status"),
        "usage_usd": run_meta.get("usage_usd"),
        "duration_s": run_meta.get("duration_s"),
    }

    return raw_rows, norm_rows, stats, apify_metadata

