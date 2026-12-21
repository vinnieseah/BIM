"""Ingestion statistics calculation and summary formatting module."""

from __future__ import annotations

from typing import Any, Dict, List, Set

SPONSORS_BUSINESS_FIELDS = [
    "source_platform",
    "content_type",
    "publisher",
    "content_url",
    "title",
    "content_text",
    "published_at",
    "published_end",
    "sponsors_raw",
    "media_urls",
]

META_BUSINESS_FIELDS = [
    "meta_ad_id",
    "page_name",
    "page_about",
    "display_format",
    "is_active",
    "publisher_platform",
    "spend_json",
    "reach_estimate_json",
]


def normalize_val_for_comparison(val: Any) -> Any:
    """Normalize values for robust equality checking."""
    if val is None:
        return None
    if isinstance(val, list):
        return [normalize_val_for_comparison(v) for v in val]
    if isinstance(val, dict):
        return {k: normalize_val_for_comparison(v) for k, v in val.items()}
    return str(val).strip()


def are_business_fields_equal(
    incoming_row: Dict[str, Any],
    existing_row: Dict[str, Any],
    business_fields: Set[str],
) -> bool:
    """Compare business fields between incoming and existing records, ignoring operational metadata."""
    for field in business_fields:
        in_val = incoming_row.get(field)
        ex_val = existing_row.get(field)

        # Normalize empty/null values
        if in_val is None and ex_val is None:
            continue

        # Handle datetime / timestamp comparisons
        if "at" in field or "date" in field or field in ("published_at", "published_end", "scraped_at"):
            in_dt = parse_timestamp(str(in_val)) if in_val is not None else None
            ex_dt = parse_timestamp(str(ex_val)) if ex_val is not None else None
            if in_dt or ex_dt:
                if in_dt != ex_dt:
                    return False
                continue

        # Handle string comparisons
        if str(in_val or "").strip() != str(ex_val or "").strip():
            return False

    return True


def has_meaningful_change(
    incoming_row: Dict[str, Any],
    existing_row: Dict[str, Any],
    business_fields: List[str],
) -> bool:
    """Check if any business field differs between incoming and existing record."""
    from config import parse_timestamp

    for field in business_fields:
        inc_raw = incoming_row.get(field)
        exp_raw = existing_row.get(field)

        # Safe update logic: if incoming is None/empty, it doesn't overwrite existing
        if inc_raw is None or inc_raw == [] or inc_raw == "":
            continue

        # Handle datetimes
        if field in ("published_at", "published_end", "scraped_at", "loaded_at"):
            in_dt = parse_timestamp(str(inc_raw)) if inc_raw is not None else None
            ex_dt = parse_timestamp(str(exp_raw)) if exp_raw is not None else None
            if in_dt or ex_dt:
                if in_dt != ex_dt:
                    return True
                continue

        inc_val = normalize_val_for_comparison(inc_raw)
        exp_val = normalize_val_for_comparison(exp_raw)

        if inc_val != exp_val:
            return True

    return False


def classify_records(
    incoming_rows: List[Dict[str, Any]],
    existing_rows_map: Dict[str, Dict[str, Any]],
    business_fields: List[str],
) -> tuple[int, int, int]:
    """Classify incoming rows into (added_count, updated_count, unchanged_count)."""
    added = 0
    updated = 0
    unchanged = 0

    for row in incoming_rows:
        rec_id = row["record_id"]
        if rec_id not in existing_rows_map:
            added += 1
        else:
            existing_row = existing_rows_map[rec_id]
            if has_meaningful_change(row, existing_row, business_fields):
                updated += 1
            else:
                unchanged += 1

    return added, updated, unchanged


def classify_meta_records(
    incoming_meta_records: List[Dict[str, Any]],
    incoming_meta_sponsors: List[Dict[str, Any]],
    existing_meta_map: Dict[str, Dict[str, Any]],
    existing_sponsors_map: Dict[str, Dict[str, Any]],
) -> tuple[int, int, int]:
    """Classify Meta records checking both meta table and sponsors table representations."""
    added = 0
    updated = 0
    unchanged = 0

    meta_sponsors_map = {s["record_id"]: s for s in incoming_meta_sponsors}

    for meta_rec in incoming_meta_records:
        rec_id = meta_rec["record_id"]
        meta_exists = rec_id in existing_meta_map
        sponsors_exists = rec_id in existing_sponsors_map

        if not meta_exists and not sponsors_exists:
            added += 1
        else:
            meta_changed = False
            if meta_exists:
                meta_changed = has_meaningful_change(meta_rec, existing_meta_map[rec_id], META_BUSINESS_FIELDS)

            sponsors_changed = False
            if sponsors_exists and rec_id in meta_sponsors_map:
                sponsors_changed = has_meaningful_change(meta_sponsors_map[rec_id], existing_sponsors_map[rec_id], SPONSORS_BUSINESS_FIELDS)

            if meta_changed or sponsors_changed:
                updated += 1
            else:
                unchanged += 1

    return added, updated, unchanged


def format_ingestion_summary_report(
    website_stats: Dict[str, Any],
    meta_stats: Dict[str, Any],
    telegram_stats: Dict[str, Any],
    merge_status: str,
) -> str:
    """Format the required structured BIM INGESTION SUMMARY text box."""
    lines = [
        "========== BIM INGESTION SUMMARY ==========",
        "",
        "Website",
        f"Raw:       {website_stats.get('raw', 0)}",
        f"Valid:     {website_stats.get('valid', 0)}",
        f"Added:     {website_stats.get('added', 0)}",
        f"Updated:   {website_stats.get('updated', 0)}",
        f"Unchanged: {website_stats.get('unchanged', 0)}",
        f"Skipped:   {website_stats.get('skipped', 0)}",
        "",
        "Meta",
        f"Raw:             {meta_stats.get('raw', 0)}",
        f"Valid sponsored: {meta_stats.get('valid', 0)}",
        f"Added:           {meta_stats.get('added', 0)}",
        f"Updated:         {meta_stats.get('updated', 0)}",
        f"Unchanged:       {meta_stats.get('unchanged', 0)}",
        f"Skipped:         {meta_stats.get('skipped', 0)}",
        "",
        "Telegram",
        f"Raw returned:             {telegram_stats.get('raw_returned', 0)}",
        f"Raw new:                  {telegram_stats.get('raw_new', 0)}",
        f"Raw duplicates:           {telegram_stats.get('raw_duplicates', 0)}",
        f"Inside reporting window:  {telegram_stats.get('inside_window', 0)}",
        f"Outside reporting window: {telegram_stats.get('outside_window', 0)}",
        f"Valid normalized:         {telegram_stats.get('valid_normalized', 0)}",
        f"Added:                    {telegram_stats.get('added', 0)}",
        f"Updated:                  {telegram_stats.get('updated', 0)}",
        f"Unchanged:                {telegram_stats.get('unchanged', 0)}",
        f"Skipped:                  {telegram_stats.get('skipped', 0)}",
        "",
        "BigQuery MERGE:",
        merge_status.upper(),
        "===========================================",
    ]
    return "\n".join(lines)


def evaluate_sponsor_extraction_quality(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Measure original sponsor extraction quality across normalized eligible sponsored records."""
    import re
    from config import SGT_TZ, parse_timestamp

    missing_titles = 0
    missing_urls = 0
    missing_original_sponsors = 0
    malformed_sponsor_labels = 0
    excessive_text_sponsor_labels = 0
    pub_dates_sgt: List[str] = []

    for rec in records:
        if not str(rec.get("title") or "").strip():
            missing_titles += 1
        if not str(rec.get("content_url") or "").strip():
            missing_urls += 1
        raw_list = rec.get("sponsors_raw") or []
        clean_labels = [str(x).strip() for x in raw_list if str(x or "").strip()]
        if not clean_labels:
            missing_original_sponsors += 1
        else:
            has_malformed = False
            has_excessive = False
            for lbl in clean_labels:
                if len(lbl) > 80 or len(lbl.split()) >= 10:
                    has_excessive = True
                if re.search(r"<[^>]+>|https?://|[\{\}\[\]]|^[\\W_]+$", lbl):
                    has_malformed = True
            if has_malformed or has_excessive:
                malformed_sponsor_labels += 1
            if has_excessive:
                excessive_text_sponsor_labels += 1

        pub_dt = parse_timestamp(rec.get("published_at"))
        if pub_dt is not None:
            pub_dates_sgt.append(pub_dt.astimezone(SGT_TZ).date().isoformat())

    return {
        "eligible_sponsored": len(records),
        "missing_titles": missing_titles,
        "missing_urls": missing_urls,
        "missing_original_sponsors": missing_original_sponsors,
        "malformed_sponsor_labels": malformed_sponsor_labels,
        "excessive_text_sponsor_labels": excessive_text_sponsor_labels,
        "earliest_valid_pub_sgt": min(pub_dates_sgt) if pub_dates_sgt else None,
        "latest_valid_pub_sgt": max(pub_dates_sgt) if pub_dates_sgt else None,
    }


