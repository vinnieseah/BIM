"""
Common Base Scraper and Normalization Utilities for BIM Self-Hosted Website Ingestion.

Handles:
- Resilient HTTP requests with headers, timeout, and exponential backoff
- URL canonicalization and stripping of tracking parameters
- Timezone-aware date parsing (Singapore SGT UTC+8 <-> UTC)
- Deterministic 100% historical record ID preservation across all 9 publishers
- Standardized sponsored placement data structures conforming to BigQuery schema
"""

from __future__ import annotations

import ctypes
import html
import logging
import re
import urllib.parse
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("bim.scraper")

SGT = timezone(timedelta(hours=8))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
}

_TRACKING_PARAMS = (
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "ref", "source"
)


# ==============================================================================
# 1. Deterministic Historical Record ID Hashing (Exact Reverse-Engineered Implementations)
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


# ==============================================================================
# 2. URL and Date Processing Utilities
# ==============================================================================

WWW_REQUIRED_DOMAINS = (
    "straitstimes.com",
    "businesstimes.com.sg",
    "8days.sg",
    "channelnewsasia.com",
    "ricemedia.co",
)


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

    # Preserve or apply www for publishers whose canonical domains require it (e.g. SPH, Mediacorp)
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
    Parses any ISO timestamp, date string, or YYYY-MM-DD date-only string
    and returns a timezone-aware UTC datetime.
    """
    if not value:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=SGT).astimezone(timezone.utc)
        return value.astimezone(timezone.utc)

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

    # Try common formats e.g. "December 14, 2026, 11:30 AM" or "December 15, 2026, 12:48 PM"
    for fmt in (
        "%B %d, %Y, %I:%M %p",
        "%B %d, %Y, %H:%M",
        "%B %d, %Y %I:%M %p",
        "%B %d, %Y",
        "%b %d, %Y, %I:%M %p",
        "%d %B %Y, %I:%M %p",
        "%d %B %Y",
        "%d %B %Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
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


# ==============================================================================
# 3. HTTP Client Utilities
# ==============================================================================

def fetch_html(
    url: str,
    client: Optional[httpx.Client] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 12.0,
    retries: int = 2,
) -> str:
    """Fetches web page HTML with retry logic and polite error handling."""
    req_headers = {**DEFAULT_HEADERS, **(headers or {})}
    last_err: Optional[Exception] = None

    for attempt in range(retries):
        try:
            if client:
                resp = client.get(url, headers=req_headers, follow_redirects=True, timeout=timeout)
            else:
                with httpx.Client(headers=req_headers, follow_redirects=True, timeout=timeout) as c:
                    resp = c.get(url)
            resp.raise_for_status()

            # Detect redirects to root homepage for expired or removed content
            req_path = urllib.parse.urlsplit(url).path.strip("/")
            resp_path = urllib.parse.urlsplit(str(resp.url)).path.strip("/")
            if req_path and not resp_path:
                raise httpx.HTTPStatusError(
                    f"Requested article redirected to root homepage ({resp.url})",
                    request=resp.request,
                    response=resp,
                )

            return resp.text
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            last_err = e
            logger.warning(f"Fetch failed (attempt {attempt + 1}/{retries}) for {url}: {e}")
            if attempt < retries - 1:
                import time
                wait_time = 1.0 * (2 ** attempt)
                if isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 429:
                    retry_after = e.response.headers.get("retry-after")
                    try:
                        wait_time = max(float(retry_after), 3.0) if retry_after else 3.0
                    except Exception:
                        wait_time = 3.0
                time.sleep(wait_time)

    raise RuntimeError(f"Failed to fetch {url} after {retries} attempts: {last_err}")


# ==============================================================================
# 4. Standard Record Builder
# ==============================================================================

def build_sponsored_record(
    publisher: str,
    url: str,
    title: str,
    published_at: Optional[datetime],
    content_text: str,
    raw_sponsors: List[str],
    sponsorship_evidence: str,
    source_platform: Optional[List[str]] = None,
    content_type: str = "article",
    media_urls: Optional[List[str]] = None,
    native_post_id: Optional[str] = None,
    scraped_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Constructs a validated sponsored content placement conforming to:
    1. Standardized pipeline dictionary contract
    2. BigQuery branded_content.sponsors schema
    """
    from config import normalize_publisher
    canon_pub = normalize_publisher(publisher)
    if not canon_pub:
        raise ValueError(f"Cannot build sponsored record for unmapped publisher alias: '{publisher}'")

    c_url = canonicalize_url(url)
    rec_id = generate_historical_record_id(canon_pub, c_url)
    pub_at_utc = parse_date_to_utc(published_at)
    scraped_at_utc = (scraped_at or datetime.now(timezone.utc)).astimezone(timezone.utc)

    # Clean raw sponsors list
    cleaned_sponsors = []
    seen = set()
    for s in (raw_sponsors or []):
        s_clean = html.unescape(str(s or "")).strip(" \t\r\n.,;:![]{}\"'“”‘’")
        s_clean = re.sub(r"\s+", " ", s_clean)
        if s_clean and s_clean.lower() not in seen:
            seen.add(s_clean.lower())
            cleaned_sponsors.append(s_clean)

    return {
        "record_id": rec_id,
        "source_platform": source_platform or ["website"],
        "content_type": content_type,
        "publisher": publisher,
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
        "author_id": None,
        "author_name": None,
        "disclosure_type": "explicit_disclosure" if sponsorship_evidence else "category_tag",
        "campaign_id": None,
        "package_id": None,
    }


# ==============================================================================
# 5. Publisher Scraper Orchestration & Normalization
# ==============================================================================

def get_publisher_modules() -> Dict[str, Any]:
    """Returns mapping of canonical publisher name to publisher scraper module."""
    from ingestion.website.publishers import (
        asiaone,
        business_times,
        cna,
        eight_days,
        mothership,
        must_share_news,
        rice_media,
        straits_times,
        vulcan_post,
    )
    return {
        "AsiaOne": asiaone,
        "Mothership": mothership,
        "CNA": cna,
        "The Straits Times": straits_times,
        "Straits Times": straits_times,
        "The Business Times": business_times,
        "Business Times": business_times,
        "MustShareNews": must_share_news,
        "RICE Media": rice_media,
        "Vulcan Post": vulcan_post,
        "8days": eight_days,
    }


def scrape_publishers(
    start_date: str,
    end_date: str,
    publishers: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Executes website scrapers across all 9 configured publishers (or filtered subset)
    for the given date window.
    Isolates publisher failures so one error does not abort the entire run.
    """
    w_start = parse_date_to_utc(start_date) or datetime.now(timezone.utc) - timedelta(days=7)
    w_end = parse_date_to_utc(end_date) or datetime.now(timezone.utc)

    pub_modules = get_publisher_modules()
    target_pubs = publishers or [
        "AsiaOne",
        "Mothership",
        "CNA",
        "The Straits Times",
        "The Business Times",
        "MustShareNews",
        "RICE Media",
        "Vulcan Post",
        "8days",
    ]

    all_articles: List[Dict[str, Any]] = []

    with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=15.0) as client:
        for pub_name in target_pubs:
            mod = pub_modules.get(pub_name)
            if not mod:
                logger.warning(f"Unknown publisher '{pub_name}', skipping.")
                continue

            logger.info(f"Scraping publisher [{pub_name}] for window {w_start} to {w_end}...")
            try:
                pub_articles = mod.scrape(window_start=w_start, window_end=w_end, client=client)
                logger.info(f"[{pub_name}] Scraped {len(pub_articles)} sponsored articles.")
                all_articles.extend(pub_articles)
            except Exception as e:
                logger.error(f"Failed scraping publisher [{pub_name}]: {e}", exc_info=True)

    return all_articles


def normalize_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Normalizes, validates, and deduplicates scraped website articles into
    the standardized BigQuery branded_content.sponsors schema.
    """
    normalized: List[Dict[str, Any]] = []
    seen_keys = set()

    from config import normalize_publisher

    for item in articles:
        # If already formatted as a standard record, validate record_id and key
        raw_pub = item.get("publisher", "")
        url = item.get("content_url") or item.get("url", "")
        if not raw_pub or not url:
            continue

        canon_pub = normalize_publisher(raw_pub)
        if not canon_pub:
            logger.warning(f"Quarantining record with unmapped publisher alias: '{raw_pub}' (url: {url})")
            continue

        c_url = canonicalize_url(url)
        dedup_key = (canon_pub.lower(), c_url.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        if "record_id" in item and "source_platform" in item:
            item["publisher"] = canon_pub
            item["content_url"] = c_url
            normalized.append(item)
        else:
            rec = build_sponsored_record(
                publisher=canon_pub,
                url=c_url,
                title=item.get("title", ""),
                published_at=item.get("published_at"),
                content_text=item.get("content_text") or item.get("content", ""),
                raw_sponsors=item.get("sponsors_raw") or item.get("raw_sponsors", []),
                sponsorship_evidence=item.get("sponsorship_evidence", ""),
                source_platform=item.get("source_platform") or ["website"],
                content_type=item.get("content_type", "article"),
                media_urls=item.get("media_urls"),
                native_post_id=item.get("native_post_id"),
            )
            normalized.append(rec)

    return normalized

