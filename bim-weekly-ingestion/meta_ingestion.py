"""Meta Ads Apify task ingestion, normalization, and deduplication logic."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Counter, Dict, List, Tuple

from apify_client import ApifyClient
from config import (
    META_TASK_ID,
    canonical_publisher,
    clean_string,
    parse_timestamp,
    to_utc_iso,
)


def stable_record_id(prefix: str, identity: str) -> str:
    """Generate 16-digit stable record_id using SHA-256 digest."""
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    numeric_id = int(digest, 16) % 10**16
    return f"{prefix}_{numeric_id:016d}"


def bool_or_none(value: Any) -> bool | None:
    """Convert value to bool or None."""
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().casefold()
    if text in {"true", "1", "yes", "active"}:
        return True
    if text in {"false", "0", "no", "inactive"}:
        return False
    return None


def json_string(value: Any) -> str | None:
    """Serialize value to compact JSON string."""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def normalized_platforms(value: Any) -> list[str]:
    """Normalize publisher_platform list."""
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    seen: set[str] = set()

    for item in values:
        platform = clean_string(item)
        if platform is None:
            continue
        platform = platform.casefold()
        if platform not in seen:
            seen.add(platform)
            result.append(platform)

    return result


def collect_media_urls(row: dict[str, Any], snapshot: dict[str, Any]) -> list[str]:
    """Collect image/video media URLs from Meta scraper payload."""
    urls: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        text = clean_string(value)
        if text and text.startswith(("http://", "https://")) and text not in seen:
            seen.add(text)
            urls.append(text)

    def walk_media(value: Any, key_hint: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                lowered = key.casefold()
                if isinstance(child, str) and "url" in lowered and any(
                    token in lowered for token in ("image", "video", "thumbnail")
                ):
                    add(child)
                else:
                    walk_media(child, lowered)
        elif isinstance(value, list):
            for child in value:
                if isinstance(child, str) and any(
                    token in key_hint for token in ("image", "video", "thumbnail")
                ):
                    add(child)
                else:
                    walk_media(child, key_hint)

    walk_media(row.get("media"), "media")
    walk_media(row.get("additional_assets"), "additional_assets")
    walk_media(snapshot.get("images"), "images")
    walk_media(snapshot.get("videos"), "videos")
    walk_media(snapshot.get("cards"), "cards")
    walk_media(snapshot.get("extra_images"), "extra_images")
    walk_media(snapshot.get("extra_videos"), "extra_videos")

    media = row.get("media")
    if isinstance(media, dict):
        add(media.get("primary_thumbnail"))

    return urls


def first_string(*values: Any) -> str | None:
    """Return the first non-empty string."""
    for value in values:
        text = clean_string(value)
        if text is not None:
            return text
    return None


def first_list_string(value: Any) -> str | None:
    """Return the first non-empty string element from a list."""
    if not isinstance(value, list):
        return None
    for item in value:
        text = clean_string(item)
        if text:
            return text
    return None


def normalize_paid_meta_row(
    row: dict[str, Any],
    run_meta: dict[str, str],
    loaded_at: str,
    meta_start: datetime,
    meta_end: datetime,
) -> tuple[dict[str, Any], dict[str, Any]] | tuple[None, str]:
    """Normalize raw Meta scraper item into (sponsors_record, meta_record)."""
    ad = row.get("ad")
    if not isinstance(ad, dict):
        return None, "missing_ad_object"

    snapshot = ad.get("snapshot")
    if not isinstance(snapshot, dict):
        return None, "missing_snapshot"

    branded_content = snapshot.get("branded_content")
    if not isinstance(branded_content, dict):
        return None, "not_branded"

    sponsor_name = clean_string(branded_content.get("page_name"))
    if sponsor_name is None:
        return None, "not_branded"

    publisher_raw = first_string(
        snapshot.get("page_name"),
        ad.get("page_name"),
        row.get("page_name"),
    )
    publisher = canonical_publisher(publisher_raw)
    if publisher is None:
        return None, f"unknown_publisher:{publisher_raw or 'missing'}"

    # Filter Meta ads by published_at timestamp boundary: meta_start <= published_at < meta_end
    published_at_dt = parse_timestamp(row.get("start_date") or ad.get("start_date"))
    if published_at_dt and not (meta_start <= published_at_dt < meta_end):
        return None, "outside_30d_window"

    meta_ad_id = first_string(
        ad.get("ad_archive_id"),
        row.get("id"),
        ad.get("ad_id"),
    )
    if meta_ad_id is None:
        return None, "missing_meta_ad_id"

    record_id = stable_record_id("meta_ads", f"ad:{meta_ad_id}")
    platforms = normalized_platforms(
        ad.get("publisher_platform") or row.get("platforms")
    )
    media = row.get("media") if isinstance(row.get("media"), dict) else {}
    additional_assets = (
        row.get("additional_assets")
        if isinstance(row.get("additional_assets"), dict)
        else {}
    )

    display_format = first_string(snapshot.get("display_format"), media.get("type"))
    content_type = first_string(media.get("type"), display_format)
    if content_type:
        content_type = content_type.casefold()

    content_url = first_string(
        row.get("ad_url"),
        f"https://www.facebook.com/ads/library/?id={meta_ad_id}",
    )
    title = first_string(
        row.get("title"),
        snapshot.get("title"),
        first_list_string(additional_assets.get("titles")),
    )
    content_text = first_string(
        row.get("text"),
        (snapshot.get("body") or {}).get("text")
        if isinstance(snapshot.get("body"), dict)
        else None,
        first_list_string(additional_assets.get("texts")),
    )
    published_at = to_utc_iso(row.get("start_date") or ad.get("start_date"))
    published_end = to_utc_iso(row.get("end_date") or ad.get("end_date"))
    scraped_at = to_utc_iso(row.get("scraped_at")) or loaded_at

    sponsors_record = {
        "record_id": record_id,
        "source_platform": platforms if platforms else ["facebook"],
        "content_type": content_type or "ad",
        "publisher": publisher,
        "content_url": content_url,
        "title": title,
        "content_text": content_text,
        "published_at": published_at,
        "published_end": published_end,
        "sponsors_raw": [sponsor_name] if sponsor_name else [],
        "media_urls": collect_media_urls(row, snapshot),
        "scraped_at": scraped_at,
    }

    spend_payload = {
        "spend": ad.get("spend"),
        "currency": ad.get("currency"),
        "impressions": ad.get("impressions_with_index"),
    }
    spend_payload_value = (
        None if all(v is None for v in spend_payload.values()) else spend_payload
    )

    reach_payload = {
        "reach_estimate": ad.get("reach_estimate"),
        "targeted_or_reached_countries": ad.get("targeted_or_reached_countries"),
        "countries": row.get("countries"),
    }
    reach_payload_value = (
        None if all(v is None for v in reach_payload.values()) else reach_payload
    )

    meta_record = {
        "record_id": record_id,
        "meta_ad_id": meta_ad_id,
        "page_name": publisher_raw,
        "page_about": None,
        "display_format": display_format,
        "is_active": bool_or_none(row.get("is_active")),
        "publisher_platform": platforms,
        "spend_json": json_string(spend_payload_value),
        "reach_estimate_json": json_string(reach_payload_value),
        "apify_dataset_id": run_meta.get("apify_dataset_id"),
        "apify_run_id": run_meta.get("apify_run_id"),
        "apify_task_id": run_meta.get("apify_task_id"),
        "apify_actor_id": run_meta.get("apify_actor_id"),
        "loaded_at": loaded_at,
        "source_raw_json": json_string(row),
    }

    return sponsors_record, meta_record


def run_meta_ingestion(
    apify_client: ApifyClient,
    meta_start: datetime,
    meta_end: datetime,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Execute single 30-day rolling Meta scrape and normalize records."""
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    print(f"\n--- Running 30-Day Rolling Meta Ads Scrape ({meta_start} -> {meta_end}) ---")
    items, run_meta = apify_client.run_task_and_get_dataset(
        publisher_name="Meta Ads",
        task_id=META_TASK_ID,
        window_start=meta_start,
        window_end=meta_end,
    )

    sponsors_raw_list: List[Dict[str, Any]] = []
    meta_raw_list: List[Dict[str, Any]] = []
    counters: Counter[str] = Counter()

    for row in items:
        res = normalize_paid_meta_row(row, run_meta, loaded_at, meta_start, meta_end)
        if res[0] is None:
            counters[f"skipped_{res[1]}"] += 1
            continue
        sp_rec, meta_rec = res
        sponsors_raw_list.append(sp_rec)
        meta_raw_list.append(meta_rec)
        counters["kept"] += 1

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

    skipped_non_branded = sum(
        count for name, count in counters.items() if name.startswith("skipped_")
    )

    summary_stats = {
        "retrieved": len(items),
        "sponsored_kept": len(sponsors_raw_list),
        "in_batch_duplicates_removed": in_batch_dups,
        "skipped_non_branded": skipped_non_branded,
        "after_deduplication": len(meta_records),
        "task_id": META_TASK_ID,
        "skipped_reasons": {
            name.replace("skipped_", ""): count
            for name, count in counters.items()
            if name.startswith("skipped_")
        },
    }

    print(
        f"[Meta Ads] Retrieved: {len(items)}, Sponsored/Branded: {len(sponsors_raw_list)}, "
        f"In-Batch Dups Removed: {in_batch_dups}, Skipped Non-Branded: {skipped_non_branded}, Deduplicated: {len(meta_records)}"
    )

    return sponsors_records, meta_records, summary_stats
