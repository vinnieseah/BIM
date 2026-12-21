"""Meta Ads Apify task ingestion, strict Python date window enforcement, and normalisation."""

from __future__ import annotations

import copy
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Tuple
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from apify_client import ApifyClient
from config import META_TASK_ID, clean_string, first_string, parse_timestamp
from normalizers.meta_normalizer import normalize_paid_meta_row


def update_meta_url_dates(url_str: str, window_start: date, window_end: date) -> str:
    """Update or inject start_date[min] and start_date[max] query params into Facebook Ad Library URL."""
    try:
        parsed = urlparse(url_str)
        query = parse_qs(parsed.query)
        query["start_date[min]"] = [window_start.isoformat()]
        query["start_date[max]"] = [window_end.isoformat()]
        new_query = urlencode(query, doseq=True)
        return urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            new_query,
            parsed.fragment,
        ))
    except Exception:
        return url_str


def build_meta_run_input(
    saved_input: dict[str, Any],
    window_start: date,
    window_end: date,
) -> dict[str, Any]:
    """Preserve saved task configuration, update URLAds date params, and set top-level date filters."""
    run_input = copy.deepcopy(saved_input or {})
    run_input["startDate"] = window_start.isoformat()
    run_input["endDate"] = window_end.isoformat()
    run_input["activeStatus"] = "ALL"

    url_ads = run_input.get("URLAds")
    if isinstance(url_ads, list):
        updated_urls = []
        for item in url_ads:
            if isinstance(item, dict) and "url" in item:
                item_copy = copy.deepcopy(item)
                item_copy["url"] = update_meta_url_dates(item_copy["url"], window_start, window_end)
                updated_urls.append(item_copy)
            else:
                updated_urls.append(item)
        run_input["URLAds"] = updated_urls

    return run_input


def run_meta_pipeline(
    apify_client: ApifyClient,
    window_start: datetime | date,
    window_end: datetime | date,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Execute Meta task BTfx84xdG8NwBy9q7, enforce strict Python date window, normalize, and log stats."""
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    win_start_date = window_start.date() if isinstance(window_start, datetime) else window_start
    win_end_date = window_end.date() if isinstance(window_end, datetime) else window_end

    print(
        f"\n--- Running Meta Ads Task ({META_TASK_ID}) "
        f"Window: {win_start_date.isoformat()} -> {win_end_date.isoformat()} | activeStatus=ALL ---"
    )

    task_info = apify_client.get_task(META_TASK_ID)
    saved_input = task_info.get("input", {})
    run_input = build_meta_run_input(saved_input, win_start_date, win_end_date)

    # Log EXACT effective input sent to Apify (excluding credentials)
    print("\n[META INPUT]")
    print(f"startDate={run_input.get('startDate')}")
    print(f"endDate={run_input.get('endDate')}")
    print(f"activeStatus={run_input.get('activeStatus')}")
    print(f"searchAdvertisers={run_input.get('searchAdvertisers')}")
    print(f"URLAds={run_input.get('URLAds')}\n")

    items, run_meta = apify_client.run_task_and_get_dataset(
        publisher_name="Meta Ads",
        task_id=META_TASK_ID,
        run_input=run_input,
    )

    sponsors_raw_list: List[Dict[str, Any]] = []
    meta_raw_list: List[Dict[str, Any]] = []
    outside_meta_window_count = 0
    invalid_dates = 0
    skipped_other_count = 0

    for row in items:
        ad = row.get("ad") if isinstance(row.get("ad"), dict) else {}
        ad_archive_id = first_string(
            ad.get("ad_archive_id"),
            row.get("id"),
            ad.get("ad_id"),
            "unknown_id",
        )
        pub_at_dt = parse_timestamp(row.get("start_date") or ad.get("start_date"))

        # Enforce strict Python date boundary: window_start <= published_at < window_end
        if not pub_at_dt:
            invalid_dates += 1
            pub_date_str = "missing"
            is_in_window = False
        elif isinstance(window_start, datetime) and isinstance(window_end, datetime):
            pub_date_str = pub_at_dt.isoformat()
            is_in_window = (window_start <= pub_at_dt < window_end)
        else:
            pub_date_str = pub_at_dt.date().isoformat()
            is_in_window = (win_start_date <= pub_at_dt.date() <= win_end_date)

        if not is_in_window:
            outside_meta_window_count += 1
            print(
                f"[META WINDOW SKIP] published_at={pub_date_str} "
                f"allowed={win_start_date.isoformat()}..{win_end_date.isoformat()} "
                f"ad_archive_id={ad_archive_id}"
            )
            continue

        res = normalize_paid_meta_row(row, run_meta, loaded_at)
        if res[0] is None:
            skipped_other_count += 1
            continue

        sp_rec, meta_rec = res
        sponsors_raw_list.append(sp_rec)
        meta_raw_list.append(meta_rec)

    # Deduplicate sponsors and meta records by record_id
    dedup_sponsors: Dict[str, Dict[str, Any]] = {}
    in_batch_dups = 0
    for s in sponsors_raw_list:
        rec_id = s["record_id"]
        if rec_id in dedup_sponsors:
            in_batch_dups += 1
        if rec_id not in dedup_sponsors or (s.get("scraped_at") or "") >= (
            dedup_sponsors[rec_id].get("scraped_at") or ""
        ):
            dedup_sponsors[rec_id] = s

    dedup_meta: Dict[str, Dict[str, Any]] = {}
    for m in meta_raw_list:
        rec_id = m["record_id"]
        if rec_id not in dedup_meta or (m.get("loaded_at") or "") >= (
            dedup_meta[rec_id].get("loaded_at") or ""
        ):
            dedup_meta[rec_id] = m

    sponsors_records = list(dedup_sponsors.values())
    meta_records = list(dedup_meta.values())

    print("\n[META SUMMARY]")
    print(f"Raw Meta rows:                {len(items)}")
    print(f"Outside-window rows rejected: {outside_meta_window_count}")
    print(f"Valid in-window rows:         {len(meta_records)}\n")

    from ingestion_stats import evaluate_sponsor_extraction_quality

    quality = evaluate_sponsor_extraction_quality(sponsors_records)
    meta_stats = {
        "raw": len(items),
        "parsed_items": len(items) - invalid_dates,
        "valid": len(meta_records),
        "incoming_duplicates": in_batch_dups,
        "outside_window_rejected": outside_meta_window_count,
        "invalid_dates": invalid_dates,
        "skipped": outside_meta_window_count + skipped_other_count,
        "apify_run_id": run_meta.get("apify_run_id"),
        "apify_dataset_id": run_meta.get("apify_dataset_id"),
        "apify_task_id": META_TASK_ID,
        "apify_actor_id": run_meta.get("apify_actor_id"),
        "apify_status": run_meta.get("apify_status"),
        "usage_usd": run_meta.get("usage_usd"),
        "duration_s": run_meta.get("duration_s"),
        **quality,
    }

    return sponsors_records, meta_records, meta_stats
