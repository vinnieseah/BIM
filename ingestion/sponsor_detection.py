"""
BIM Unified Sponsorship Detection & Sponsor Extraction Engine.

Detects genuine commercial disclosures, advertorial notices, and branded sponsorships across
website content and Telegram messages without relying on redundant AI detection.

Supports:
- Verified explicit commercial disclosures ("sponsored by", "brought to you by", "in collaboration with", etc.)
- Multi-sponsor splitting and sanitization
- Publisher self-reference removal
- Shortlink destination resolution and cross-platform CTA sponsor enrichment
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
import urllib.parse
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("bim.sponsor_detection")

PUBLISHER_NAMES = {
    "mothership", "mothershipsg", "asiaone", "asiaonecom", "cna",
    "channelnewsasia", "mustsharenews", "ms news", "msnews", "the business times",
    "business times", "biztimes", "the straits times", "straits times",
    "straitstimes", "8days", "eight_days", "eightdays", "vulcan post",
    "vulcanpost", "rice", "rice media", "ricemedia"
}

# Explicit commercial disclosure patterns and their evidence categories
COMMERCIAL_PATTERNS = [
    # 1. Mothership / Standard [Ad] prefix
    (r"(?i)\[\s*ad\s*\]", "bracket_ad", "explicit_tag"),

    # 2. In collaboration with disclosures
    (
        r"(?i)this\s+post\s+(?:was|is)\s+brought\s+to\s+you\s+in\s+collaboration\s+with\s+([^.\n]+)",
        "brought_to_you_in_collaboration",
        "commercial_collaboration"
    ),
    (
        r"(?i)produced\s+in\s+collaboration\s+with\s+([^.\n]+)",
        "produced_in_collaboration",
        "commercial_collaboration"
    ),
    (
        r"(?i)in\s+collaboration\s+with\s+([^.\n]+)",
        "in_collaboration_with",
        "commercial_collaboration"
    ),

    # 3. Vulcan Post bracketed advertorial notice
    (
        r"(?i)\[\s*this\s+is\s+a\s+(?:sponsored|spnosored)\s+article(?:\s+written\s+in\s+collaboration\s+with|\s+with)?\s*([^\]\n]*)\]",
        "vulcan_sponsored_article",
        "advertorial_disclosure"
    ),

    # 4. Brought to you by / Sponsored by / Branded by
    (
        r"(?i)brought\s+to\s+you\s+(?:in\s+collaboration\s+with|by)\s+([^,.\n]+)",
        "brought_to_you_by",
        "commercial_sponsor"
    ),
    (
        r"(?i)\b(?:sponsored|branded)\s+(?:post|article|content|video|piece)?\s*(?:written\s+in\s+collaboration\s+with|by)\s+([^,.\n]+)",
        "sponsored_by",
        "commercial_sponsor"
    ),


    # 5. Partnership disclosures
    (
        r"(?i)this\s+post\s+is\s+in\s+partnership\s+with\s+([^.\n]+)",
        "post_in_partnership_with",
        "commercial_partnership"
    ),
    (
        r"(?i)in\s+partnership\s+with\s+([^.\n]+)",
        "in_partnership_with",
        "commercial_partnership"
    ),

    # 6. Paid partnership / Advertorial
    (r"(?i)\bpaid\s+partnership\b", "paid_partnership", "paid_partnership"),
    (r"(?i)\badvertorial\b", "advertorial", "advertorial_disclosure"),
    (r"(?i)-advertorial-", "advertorial_slug", "advertorial_disclosure"),

    # 7. Presented by / Powered by / Supported by
    (r"(?i)\bpresented\s+by\s+([^.\n]+)", "presented_by", "commercial_presenter"),
    (r"(?i)\bpowered\s+by\s+([^.\n]+)", "powered_by", "commercial_presenter"),
    (r"(?i)\bsupported\s+by\s+([^.\n]+)", "supported_by", "commercial_presenter"),

    # 8. Standalone sponsored label
    (r"(?im)^[^\S\r\n]*sponsored[^\S\r\n]*$", "standalone_sponsored_label", "explicit_tag"),
    (r"(?i)\[\s*sponsored\s*\]", "bracket_sponsored", "explicit_tag"),
]


def normalize_text(value: Any) -> str:
    """Normalize unicode spaces and characters for deterministic matching."""
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text)
    return (
        text.replace("\u2060", " ")
        .replace("\u200b", " ")
        .replace("\ufeff", " ")
        .strip()
    )


GENERIC_NON_SPONSORS = {
    "linktr.ee", "linktree", "bit.ly", "tinyurl.com", "instagram", "facebook",
    "tiktok", "youtube", "telegram", "whatsapp", "twitter", "x.com"
}


def clean_sponsor_name(value: Any) -> Optional[str]:
    """Sanitizes raw extracted sponsor name, removing noise, legal affixes, and punctuation."""
    if not value:
        return None
    s = html.unescape(normalize_text(value))
    s = re.sub(r"\s+", " ", s).strip()
    # Strip brackets, quotes, trailing periods
    s = s.strip(" \t\r\n.,;:![]{}\"'“”‘’")
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    # Strip leading 'the ' if followed by proper noun
    s = re.sub(r"(?i)^the\s+", "", s).strip()
    # Strip trailing CTA phrases like 'find out more', 'learn more'
    s = re.sub(r"(?i)\s+(?:through|read more|learn more|find out more|click here|at\s+https?://\S+).*$", "", s).strip()
    s = s.rstrip(" .,:;!-")
    if not s or len(s) > 120 or s.lower() in PUBLISHER_NAMES or s.lower() in GENERIC_NON_SPONSORS:
        return None
    return s


def split_multiple_sponsors(raw_sponsor_string: str) -> List[str]:
    """Splits multi-sponsor strings (e.g. 'Brand A and Brand B') into discrete sponsor identities."""
    if not raw_sponsor_string:
        return []
    # Split on ' and ' or commas separating distinct entities, but preserve '&'
    # as '&' is typically part of a company or brand name (e.g. S&P, Sidec & Digital Economy).
    parts = re.split(r"\s+and\s+|,\s*(?=[A-Z0-9])", raw_sponsor_string)
    results = []
    seen = set()
    for p in parts:
        cleaned = clean_sponsor_name(p)
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            results.append(cleaned)
    return results


def detect_sponsorship(
    text: str,
    publisher: Optional[str] = None,
    url: Optional[str] = None,
) -> Tuple[bool, List[str], Optional[str], Optional[str]]:
    """
    Evaluates message/article copy against verified commercial disclosure rules.
    Returns:
        (is_sponsored, raw_sponsors, sponsorship_evidence, disclosure_type)
    """
    norm_txt = normalize_text(text)
    combined_target = f"{norm_txt}\n{url or ''}"

    detected_sponsors: List[str] = []
    matched_evidences: List[str] = []
    primary_disclosure_type: Optional[str] = None

    for pattern, rule_name, disc_type in COMMERCIAL_PATTERNS:
        match = re.search(pattern, combined_target)
        if match:
            if not primary_disclosure_type:
                primary_disclosure_type = disc_type
            matched_text = match.group(0).strip()
            matched_evidences.append(matched_text)

            # If rule captures a sponsor candidate group
            if match.groups() and match.group(1):
                raw_cand = match.group(1)
                for sp in split_multiple_sponsors(raw_cand):
                    if sp not in detected_sponsors:
                        detected_sponsors.append(sp)

    is_sponsored = len(matched_evidences) > 0
    evidence_str = " | ".join(matched_evidences) if matched_evidences else None

    return is_sponsored, detected_sponsors, evidence_str, primary_disclosure_type


def extract_cta_urls(text: str) -> List[str]:
    """Extracts all HTTP/HTTPS URLs from message text."""
    if not text:
        return []
    return re.findall(r"https?://[^\s<>\"')]+", text)


def detect_commercial_disclosure(
    text: str,
    publisher: Optional[str] = None,
    url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluates message/article copy against verified commercial disclosure rules.
    Returns structured dictionary:
        {
            "is_commercial": bool,
            "raw_sponsors": List[str],
            "evidence": Optional[str],
            "disclosure_type": Optional[str],
            "cta_urls": List[str],
        }
    """
    is_sp, sponsors, evidence, disc_type = detect_sponsorship(text, publisher=publisher, url=url)
    return {
        "is_commercial": is_sp,
        "raw_sponsors": sponsors,
        "evidence": evidence,
        "disclosure_type": disc_type,
        "cta_urls": extract_cta_urls(text),
    }


def is_commercial_post(text: str, publisher: Optional[str] = None) -> bool:
    """Convenience boolean check for commercial disclosure."""
    is_sp, _, _, _ = detect_sponsorship(text, publisher=publisher)
    return is_sp



def enrich_from_known_articles(
    telegram_records: List[Dict[str, Any]],
    known_articles: List[Dict[str, Any]],
) -> int:
    """
    When a sponsored Telegram post has empty raw_sponsors but contains a CTA link
    to a known website article, inherit the sponsor from the canonical article.
    """
    # Build lookup table from canonical URL to sponsors
    url_to_sponsors: Dict[str, List[str]] = {}
    for art in known_articles:
        sponsors = art.get("raw_sponsors") or art.get("sponsors_raw") or []
        u = art.get("content_url") or art.get("url")
        if u and sponsors:
            p = urllib.parse.urlsplit(u)
            clean_u = f"{p.netloc.lower().replace('www.', '')}{p.path.rstrip('/')}"
            url_to_sponsors[clean_u] = sponsors

    enriched_count = 0
    for rec in telegram_records:
        if rec.get("sponsors_raw") or rec.get("raw_sponsors"):
            continue

        text = rec.get("content_text") or rec.get("content") or ""
        urls = re.findall(r"https?://[^\s<>\"')]+", text)
        for cand_url in urls:
            resolved = cand_url
            try:
                p_cand = urllib.parse.urlsplit(cand_url)
                cand_host = p_cand.netloc.lower().replace("www.", "")
                if any(h in cand_host for h in ("bit.ly", "tinyurl.com", "t.co", "shorturl.at")):
                    import requests
                    r = requests.head(cand_url, allow_redirects=True, timeout=3.0, headers={"User-Agent": "Mozilla/5.0"})
                    resolved = r.url
            except Exception:
                pass

            p = urllib.parse.urlsplit(resolved)
            clean_cand = f"{p.netloc.lower().replace('www.', '')}{p.path.rstrip('/')}"
            if clean_cand in url_to_sponsors:
                matched_sponsors = list(url_to_sponsors[clean_cand])
                rec["sponsors_raw"] = matched_sponsors
                rec["raw_sponsors"] = matched_sponsors
                enriched_count += 1
                logger.info(f"Enriched Telegram post {rec.get('record_id')} with sponsors {matched_sponsors}")
                break

    return enriched_count
