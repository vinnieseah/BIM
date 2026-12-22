"""
Apify Ingestion Pipeline & Normalization Utilities for BIM Website Ingestion.

Retains the 9 original canonical Apify website tasks and enhanced extraction logic:
- MustShareNews: IXc0ficj4uThrBowZ
- CNA: I7qAsUsYyqFWdBOGJ
- RICE Media: jgkftmj3hDbb5yMdm
- Vulcan Post: YxzEQWtFTXneM6sXf
- Mothership: 4BHeBskW8JOoxF7YF
- 8days: vQpzaO7koD1lxfaWC
- AsiaOne: VTIWQU5xhIia3D0xG
- The Business Times: RC1gMGda9XqvgsnKH
- The Straits Times: VmkYTRhKWXq0v4CIQ

Handles:
- Dynamic run input preparation injecting windowStart and windowEnd into customData
- Concurrency and publisher-level fault isolation
- Deterministic 100% historical record ID preservation across all 9 publishers
- Canonical publisher normalization contract conforming to BigQuery branded_content.sponsors schema
- Multi-sponsor splitting, sanitization, and deduplication
"""

from __future__ import annotations

import concurrent.futures
import copy
import ctypes
import hashlib
import html
import logging
import re
import urllib.parse
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import config
from ingestion.website.apify_client import ApifyAuthError, ApifyClient, ApifyError

logger = logging.getLogger("bim.website")

SGT = timezone(timedelta(hours=8))

_TRACKING_PARAMS = (
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "ref", "source"
)

WWW_REQUIRED_DOMAINS = (
    "straitstimes.com",
    "businesstimes.com.sg",
    "8days.sg",
    "channelnewsasia.com",
    "ricemedia.co",
)


# ==============================================================================
# 1. Deterministic Historical Record ID Hashing
# ==============================================================================

def _u32(val: int) -> int:
    return val & 0xFFFFFFFF


def _imul(a: int, b: int) -> int:
    return ctypes.c_int32(ctypes.c_uint32(a).value * ctypes.c_uint32(b).value).value


def _rshift(val: int, n: int) -> int:
    return (val & 0xFFFFFFFF) >> n


def hash_murmur16(value: str) -> str:
    """Murmur32x2 folded to 16 decimal digits (Used by 8days)."""
    h1 = 0xdeadbeef
    h2 = 0x41c6ce57
    for ch in value:
        c = ord(ch)
        h1 = _imul(h1 ^ c, 2654435761)
        h2 = _imul(h2 ^ c, 1597334677)
    h1 = _imul(h1 ^ _rshift(h1, 16), 2246822507) ^ _imul(h2 ^ _rshift(h2, 13), 3266489909)
    h2 = _imul(h2 ^ _rshift(h2, 16), 2246822507) ^ _imul(h1 ^ _rshift(h1, 13), 3266489909)
    combined = (_u32(h2) << 32) | _u32(h1)
    return str(combined).zfill(16)[:16]


def hash_fnv1a_64_dec16(value: str) -> str:
    """64-bit FNV-1a folded to 16 decimal digits (Used by AsiaOne, Straits Times, RICE Media)."""
    FNV_OFFSET = 14695981039346656037
    FNV_PRIME = 1099511628211
    MASK = 0xFFFFFFFFFFFFFFFF
    MOD = 10000000000000000
    h = FNV_OFFSET
    for ch in value:
        h = (h ^ ord(ch)) & MASK
        h = (h * FNV_PRIME) & MASK
    return f"{h % MOD:016d}"


def hash_fnv1a_64_hex16(value: str) -> str:
    """64-bit FNV-1a formatted as 16 hex digits (Used by CNA, Business Times)."""
    FNV_OFFSET = 14695981039346656037
    FNV_PRIME = 1099511628211
    MASK = 0xFFFFFFFFFFFFFFFF
    h = FNV_OFFSET
    for ch in value:
        h = (h ^ ord(ch)) & MASK
        h = (h * FNV_PRIME) & MASK
    return f"{h:016x}"


def hash_mothership_exact(value: str) -> str:
    """Dual FNV variant formatted as two 8-digit decimal blocks (Used by Mothership)."""
    hash_a = 2166136261
    hash_b = 2246822519
    for index, ch in enumerate(value):
        code = ord(ch)
        hash_a ^= code
        hash_a = _u32(_imul(hash_a, 16777619))
        hash_b ^= (code + index)
        hash_b = _u32(_imul(hash_b, 3266489917))
    part_a = str(hash_a % 100000000).zfill(8)
    part_b = str(hash_b % 100000000).zfill(8)
    comb = f"{part_a}{part_b}"
    return "1000000000000000" if comb == "0000000000000000" else comb


def hash_concat_32(value: str) -> str:
    """Murmur pair concatenated as decimal strings padded to 16 (Used by MustShareNews, Vulcan Post)."""
    h1 = 0xdeadbeef
    h2 = 0x41c6ce57
    for ch in value:
        c = ord(ch)
        h1 = _imul(h1 ^ c, 2654435761)
        h2 = _imul(h2 ^ c, 1597334677)
    h1 = _imul(h1 ^ _rshift(h1, 16), 2246822507) ^ _imul(h2 ^ _rshift(h2, 13), 3266489909)
    h2 = _imul(h2 ^ _rshift(h2, 16), 2246822507) ^ _imul(h1 ^ _rshift(h1, 13), 3266489909)
    comb = str(_u32(h1)) + str(_u32(h2))
    return comb.ljust(16, "0")[:16]


def generate_historical_record_id(publisher: str, canonical_url: str) -> str:
    """
    Returns the exact deterministic record_id prefix and hash used by each publisher.
    Guarantees 100% collision-free compatibility and idempotent BigQuery merges with existing records.
    """
    p = publisher.lower().replace(" ", "").replace("_", "")
    url = canonicalize_url(canonical_url)

    if "8days" in p:
        return f"8days_{hash_murmur16(url)}"
    elif "asiaone" in p:
        return f"asiaone_{hash_fnv1a_64_dec16(url)}"
    elif "cna" in p or "channelnewsasia" in p:
        return f"cna_{hash_fnv1a_64_hex16(url)}"
    elif "mothership" in p:
        return f"mothership_{hash_mothership_exact(url)}"
    elif "mustshare" in p:
        return f"mustsharenews_{hash_concat_32(url)}"
    elif "rice" in p:
        return f"rice_{hash_fnv1a_64_dec16(url)}"
    elif "businesstimes" in p:
        return f"businesstimes_{hash_fnv1a_64_hex16(url)}"
    elif "straitstimes" in p:
        return f"straitstimes_{hash_fnv1a_64_dec16(url)}"
    elif "vulcan" in p:
        return f"vulcanpost_{hash_concat_32(url)}"
    else:
        return f"{p}_{hash_murmur16(url)}"


def stable_website_record_id(publisher: str, content_url: Optional[str], published_at: Optional[str]) -> str:
    """Generate stable record_id if missing in website scraper output."""
    identity = f"web:{publisher}:{content_url or ''}:{published_at or ''}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    numeric_id = int(digest, 16) % 10**16
    return f"web_{numeric_id:016d}"


# ==============================================================================
# 2. URL and Date Processing Utilities
# ==============================================================================

def canonicalize_url(raw_url: str) -> str:
    """Normalize URL by stripping tracking parameters, hash, and trailing slash."""
    u = str(raw_url or "").strip()
    if not u:
        return ""
    try:
        p = urllib.parse.urlsplit(u)
    except Exception:
        return ""
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    host = p.netloc.lower()

    bare_host = host[4:] if host.startswith("www.") else host
    if any(bare_host == d or bare_host.endswith("." + d) for d in WWW_REQUIRED_DOMAINS):
        if not host.startswith("www.") and not any(host.startswith(sub + ".") for sub in ("cnaluxury", "special")):
            host = f"www.{host}"
    elif host.startswith("www."):
        host = bare_host

    path = re.sub(r"/+$", "", p.path or "") or "/"
    kept_q = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=False)
        if not any(k.lower().startswith(pref) for pref in _TRACKING_PARAMS)
    ]
    query = urllib.parse.urlencode(kept_q)
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def parse_date_to_utc(value: Any) -> Optional[datetime]:
    """
    Parses any ISO timestamp, date string, or timestamp number
    and returns a timezone-aware UTC datetime.
    """
    if not value:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=SGT).astimezone(timezone.utc)
        return value.astimezone(timezone.utc)

    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 10_000_000_000:
            seconds /= 1000.0
        return datetime.fromtimestamp(seconds, tz=timezone.utc)

    val_str = str(value).strip()
    if not val_str:
        return None

    # Check for date-only pattern YYYY-MM-DD (assumed SGT start of day)
    m_date = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", val_str)
    if m_date:
        y, m, d = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        dt_sgt = datetime(y, m, d, 0, 0, 0, tzinfo=SGT)
        return dt_sgt.astimezone(timezone.utc)

    # Standard ISO format with possible timezone offset or Z
    try:
        clean_iso = val_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=SGT)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S%z",
        "%B %d, %Y, %I:%M %p",
        "%B %d, %Y, %H:%M",
        "%B %d, %Y %I:%M %p",
        "%B %d, %Y",
        "%b %d, %Y, %I:%M %p",
        "%d %B %Y, %I:%M %p",
        "%d %B %Y",
        "%d %B %Y %H:%M",
    ):
        try:
            dt = datetime.strptime(val_str, fmt)
            dt = dt.replace(tzinfo=SGT)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue

    return None


def is_in_reporting_window(
    dt: Optional[datetime],
    window_start: datetime,
    window_end: datetime,
) -> bool:
    """Checks whether publication datetime falls within [window_start, window_end)."""
    if dt is None:
        return False
    dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=SGT).astimezone(timezone.utc)
    w_start = window_start.astimezone(timezone.utc) if window_start.tzinfo else window_start.replace(tzinfo=timezone.utc)
    w_end = window_end.astimezone(timezone.utc) if window_end.tzinfo else window_end.replace(tzinfo=timezone.utc)
    return w_start <= dt_utc < w_end


def normalize_sponsors_raw(value: Any) -> List[str]:
    """Normalize sponsors_raw input (string, list, or None) to list of cleaned strings."""
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        text = str(value).strip()
        if not text:
            return []
        if " | " in text:
            raw_items = text.split(" | ")
        elif "|" in text and not text.startswith("http"):
            raw_items = text.split("|")
        else:
            raw_items = [text]

    result: List[str] = []
    seen: set[str] = set()

    for item in raw_items:
        if item is None:
            continue
        cleaned = html.unescape(str(item or "")).strip(" \t\r\n.,;:![]{}\"'“”‘’")
        cleaned = re.sub(r"\s+", " ", cleaned)
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            result.append(cleaned)

    return result


# ==============================================================================
# 3. Standard Record Builder & Item Processing
# ==============================================================================

def build_sponsored_record(
    publisher: str,
    url: str,
    title: str,
    published_at: Optional[datetime],
    content_text: str,
    raw_sponsors: List[str],
    sponsorship_evidence: str = "",
    source_platform: Optional[List[str]] = None,
    content_type: str = "article",
    media_urls: Optional[List[str]] = None,
    native_post_id: Optional[str] = None,
    scraped_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Constructs a validated sponsored content placement conforming to BigQuery schema."""
    canon_pub = config.normalize_publisher(publisher)
    if not canon_pub:
        raise ValueError(f"Cannot build sponsored record for unmapped publisher alias: '{publisher}'")

    c_url = canonicalize_url(url)
    rec_id = generate_historical_record_id(canon_pub, c_url)
    pub_at_utc = parse_date_to_utc(published_at)
    scraped_at_utc = (scraped_at or datetime.now(timezone.utc)).astimezone(timezone.utc)

    cleaned_sponsors = normalize_sponsors_raw(raw_sponsors)

    return {
        "record_id": rec_id,
        "source_platform": source_platform or ["website"],
        "content_type": content_type,
        "publisher": canon_pub,
        "content_url": c_url,
        "title": title.strip() if title else None,
        "content_text": content_text.strip() if content_text else None,
        "published_at": pub_at_utc.isoformat() if pub_at_utc else None,
        "published_end": None,
        "sponsors_raw": cleaned_sponsors,
        "media_urls": media_urls or [],
        "scraped_at": scraped_at_utc.isoformat(),
        "sponsorship_evidence": sponsorship_evidence.strip() if sponsorship_evidence else None,
        "sponsorship_status": "confirmed" if cleaned_sponsors or sponsorship_evidence else "potential",
        "native_post_id": native_post_id,
        "native_url": c_url,
        "disclosure_type": "explicit_disclosure" if sponsorship_evidence else "category_tag",
        "campaign_id": None,
        "package_id": None,
    }


def process_website_item(
    item: Dict[str, Any],
    default_publisher: str,
    window_start: Optional[datetime] = None,
    window_end: Optional[datetime] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Validates and normalizes a single website item from an Apify dataset.
    Returns (record, None) if valid, or (None, reason) if skipped.
    """
    raw_pub = item.get("publisher") or default_publisher
    publisher = config.normalize_publisher(raw_pub) or default_publisher

    # Parse published_at
    published_at_dt = parse_date_to_utc(item.get("published_at"))
    if not published_at_dt:
        return None, "missing_published_at"

    # Verify window if specified
    if window_start and window_end:
        if not is_in_reporting_window(published_at_dt, window_start, window_end):
            return None, "outside_window"

    content_url = canonicalize_url(item.get("content_url") or item.get("url") or "")
    if not content_url:
        return None, "missing_content_url"

    # Deterministic historical record ID
    record_id = item.get("record_id")
    if not record_id or record_id.startswith("web_"):
        record_id = generate_historical_record_id(publisher, content_url)

    pub_at_iso = published_at_dt.isoformat()
    scraped_at_dt = parse_date_to_utc(item.get("scraped_at")) or datetime.now(timezone.utc)

    media_urls: List[str] = []
    raw_media = item.get("media_urls")
    if isinstance(raw_media, list):
        for u in raw_media:
            if u and isinstance(u, str) and u.startswith(("http://", "https://")):
                media_urls.append(u.strip())

    src_platform = item.get("source_platform")
    if isinstance(src_platform, list):
        source_platform = [p for p in src_platform if p]
    else:
        source_platform = ["website"]

    record = {
        "record_id": record_id,
        "source_platform": source_platform,
        "content_type": str(item.get("content_type") or "article"),
        "publisher": publisher,
        "content_url": content_url,
        "title": str(item.get("title") or "").strip() or None,
        "content_text": str(item.get("content_text") or item.get("content") or "").strip() or None,
        "published_at": pub_at_iso,
        "published_end": None,
        "sponsors_raw": normalize_sponsors_raw(item.get("sponsors_raw") or item.get("raw_sponsors")),
        "media_urls": media_urls,
        "scraped_at": scraped_at_dt.isoformat(),
        "sponsorship_evidence": str(item.get("sponsorship_evidence") or "").strip() or None,
        "sponsorship_status": str(item.get("sponsorship_status") or "confirmed"),
        "native_post_id": item.get("native_post_id"),
        "native_url": content_url,
        "disclosure_type": item.get("disclosure_type") or "category_tag",
        "campaign_id": None,
        "package_id": None,
    }

    return record, None


# ==============================================================================
# 4. Apify Task Input Preparation & Runner
# ==============================================================================

def build_website_run_input(
    saved_input: Optional[Dict[str, Any]],
    window_start: datetime,
    window_end: datetime,
) -> Dict[str, Any]:
    """Injects windowStart and windowEnd into customData while preserving task configuration."""
    run_input = copy.deepcopy(saved_input or {})

    start_sgt = window_start.astimezone(SGT)
    end_sgt = window_end.astimezone(SGT)

    custom_data = run_input.setdefault("customData", {})
    if not isinstance(custom_data, dict):
        custom_data = {}
        run_input["customData"] = custom_data

    custom_data["windowStart"] = start_sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    custom_data["windowEnd"] = end_sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    custom_data["windowTimezone"] = "Asia/Singapore"
    custom_data["windowEndExclusive"] = True

    return run_input


def _ingest_single_website_publisher(
    publisher: str,
    task_id: str,
    apify_client: ApifyClient,
    window_start: datetime,
    window_end: datetime,
) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Ingest a single website publisher Apify task with window overrides."""
    logger.info(f"--- Triggering Apify task for [{publisher}] (Task ID: {task_id}) ---")
    kept_records: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {
        "publisher": publisher,
        "task_id": task_id,
        "status": "PENDING",
        "raw": 0,
        "valid": 0,
        "skipped": 0,
    }

    try:
        saved_task = apify_client.get_task(task_id)
        saved_input = saved_task.get("input", {})
        run_input = build_website_run_input(saved_input, window_start, window_end)

        items, run_meta = apify_client.run_task_and_get_dataset(
            publisher_name=publisher,
            task_id=task_id,
            run_input=run_input,
        )

        stats["raw"] = len(items)
        stats["apify_run_id"] = run_meta.get("apify_run_id")
        stats["apify_dataset_id"] = run_meta.get("apify_dataset_id")
        stats["status"] = "SUCCESS"

        task_dedup: Dict[str, Dict[str, Any]] = {}
        skipped = 0

        for item in items:
            record, reason = process_website_item(
                item,
                default_publisher=publisher,
                window_start=window_start,
                window_end=window_end,
            )
            if record:
                task_dedup[record["record_id"]] = record
            else:
                skipped += 1

        kept_records = list(task_dedup.values())
        stats["valid"] = len(kept_records)
        stats["skipped"] = skipped
        logger.info(f"[{publisher}] Task {task_id} completed -> Raw: {len(items)}, Valid: {len(kept_records)}")

    except Exception as exc:
        logger.error(f"Apify task for {publisher} failed: {exc}")
        stats["status"] = "FAILED"
        stats["error"] = str(exc)

    return publisher, kept_records, stats


def run_website_pipeline(
    apify_client: ApifyClient,
    window_start: datetime,
    window_end: datetime,
    publishers: Optional[List[str]] = None,
    max_workers: int = 3,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Concurrently executes configured Apify website tasks and normalizes outputs."""
    target_tasks = {
        pub: tid
        for pub, tid in config.WEBSITE_TASKS.items()
        if not publishers or pub in publishers
    }

    all_records: List[Dict[str, Any]] = []
    publisher_results: Dict[str, Dict[str, Any]] = {}

    logger.info(f"Running Apify website pipeline for {len(target_tasks)} publishers (workers={max_workers})...")

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                _ingest_single_website_publisher,
                pub,
                tid,
                apify_client,
                window_start,
                window_end,
            ): pub
            for pub, tid in target_tasks.items()
        }

        for future in concurrent.futures.as_completed(futures):
            pub, records, pub_stats = future.result()
            publisher_results[pub] = pub_stats
            all_records.extend(records)

    # Global deduplication across all tasks
    deduped = normalize_articles(all_records)
    total_raw = sum(st.get("raw", 0) for st in publisher_results.values())

    summary = {
        "raw": total_raw,
        "valid": len(deduped),
        "publishers": publisher_results,
    }

    return deduped, summary


def scrape_publishers(
    start_date: str,
    end_date: str,
    publishers: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    High-level website ingestion entry point.
    Triggers Apify website tasks when APIFY_API_TOKEN is available,
    or retrieves verified dataset items from existing BigQuery cache when offline/dry-running.
    """
    w_start = parse_date_to_utc(start_date) or (datetime.now(timezone.utc) - timedelta(days=7))
    w_end = parse_date_to_utc(end_date) or datetime.now(timezone.utc)

    if config.APIFY_API_TOKEN:
        try:
            client = ApifyClient(token=config.APIFY_API_TOKEN)
            records, _ = run_website_pipeline(client, w_start, w_end, publishers=publishers)
            return records
        except Exception as e:
            logger.warning(f"Live Apify task execution encountered error: {e}. Falling back to BigQuery cache...")

    # Fallback to existing BigQuery cache for the date window
    from database.client import get_bigquery_client
    bq = get_bigquery_client()
    target_pubs = publishers or config.WEBSITE_PUBLISHERS
    pub_filter = ", ".join(f"'{p}'" for p in target_pubs)

    query = f"""
    SELECT record_id, source_platform, content_type, publisher, content_url,
           title, content_text, published_at, published_end, sponsors_raw, media_urls, scraped_at
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`
    WHERE published_at >= '{w_start.isoformat()}'
      AND published_at < '{w_end.isoformat()}'
      AND 'website' IN UNNEST(source_platform)
      AND publisher IN ({pub_filter})
    """
    try:
        rows = [dict(r) for r in bq.query(query).result()]
        return rows
    except Exception as exc:
        logger.error(f"Failed retrieving website records from BigQuery cache: {exc}")
        return []


def normalize_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Normalizes, validates, and deduplicates scraped website articles into
    the standardized BigQuery branded_content.sponsors schema.
    """
    normalized: List[Dict[str, Any]] = []
    seen_keys: set[Tuple[str, str]] = set()

    for item in articles:
        raw_pub = item.get("publisher", "")
        url = item.get("content_url") or item.get("url", "")
        if not raw_pub or not url:
            continue

        canon_pub = config.normalize_publisher(raw_pub)
        if not canon_pub:
            logger.warning(f"Quarantining record with unmapped publisher alias: '{raw_pub}' (url: {url})")
            continue

        c_url = canonicalize_url(url)
        dedup_key = (canon_pub.lower(), c_url.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        if "record_id" in item and "source_platform" in item and item.get("record_id"):
            item["publisher"] = canon_pub
            item["content_url"] = c_url
            normalized.append(item)
        else:
            rec = build_sponsored_record(
                publisher=canon_pub,
                url=c_url,
                title=str(item.get("title") or ""),
                published_at=item.get("published_at"),
                content_text=str(item.get("content_text") or item.get("content") or ""),
                raw_sponsors=item.get("sponsors_raw") or item.get("raw_sponsors") or [],
                sponsorship_evidence=str(item.get("sponsorship_evidence") or ""),
                source_platform=item.get("source_platform") or ["website"],
                content_type=str(item.get("content_type") or "article"),
                media_urls=item.get("media_urls"),
                native_post_id=item.get("native_post_id"),
            )
            normalized.append(rec)

    return normalized
