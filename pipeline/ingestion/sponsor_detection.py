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

from pipeline.normalize import (
    GENERIC_NON_SPONSORS,
    PUBLISHER_NAMES,
    clean_sponsor_name,
    normalize_text,
    split_multiple_sponsors,
)

logger = logging.getLogger("bim.sponsor_detection")

# Explicit commercial disclosure patterns and their evidence categories
COMMERCIAL_PATTERNS = [
    # 1. Mothership / Standard [Ad] prefix
    (r"(?i)\[\s*ad\s*\]", "bracket_ad", "explicit_tag"),
    (r"(?i)\[\s*advertorial\s*\]", "bracket_advertorial", "advertorial_disclosure"),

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
        r"(?i)(?:branded\s+content:\s*)in\s+collaboration\s+with\s+([^.\n]+)",
        "in_collaboration_with",
        "commercial_collaboration"
    ),

    # 3. Vulcan Post bracketed advertorial notice
    (
        r"(?i)\[\s*this\s+is\s+a\s+(?:sponsored|spnosored)\s+article(?:\s+written\s+in\s+collaboration\s+with|\s+with)?\s*([^\]\n]*)\]",
        "vulcan_sponsored_article",
        "advertorial_disclosure"
    ),

    # 4. Brought to you by / Sponsored by / Branded by (supports dot-notation brands e.g. gov.sg)
    (
        r"(?i)brought\s+to\s+you\s+(?:in\s+collaboration\s+with|by)\s+([a-zA-Z0-9_\-&/.\t ]+?)(?=\s+(?:makes|made|brought|that|which|to|has|is|was|helps|for)\b|\s*(?:\.|\n|\r|,|$))",
        "brought_to_you_by",
        "commercial_sponsor"
    ),
    (
        r"(?i)\b(?:sponsored|branded)\s+(?:post|article|content|video|piece)?\s*(?:written\s+in\s+collaboration\s+with|by)\s+([a-zA-Z0-9_\-&/.\t ]+?)(?=\s+(?:makes|made|brought|that|which|to|has|is|was|helps|for)\b|\s*(?:\.|\n|\r|,|$))",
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
        r"(?i)(?:branded\s+content:\s*)in\s+partnership\s+with\s+([^.\n]+)",
        "in_partnership_with",
        "commercial_partnership"
    ),

    # 6. Paid partnership / Advertorial / Branded Content
    (r"(?i)\bpaid\s+partnership\b", "paid_partnership", "paid_partnership"),
    (r"(?i)\badvertorial\b", "advertorial", "advertorial_disclosure"),
    (r"(?i)-advertorial-", "advertorial_slug", "advertorial_disclosure"),
    (r"(?i)\bbranded\s+content\b", "branded_content", "commercial_sponsor"),

    # 7. Presented by (explicit commercial presenter)
    (r"(?i)\bpresented\s+by\s+([a-zA-Z0-9_\-&/.\t ]+?)(?=\s+(?:at|on|in|to|for)\b|\s*(?:\.|\n|\r|,|$))", "presented_by", "commercial_presenter"),

    # 8. Standalone sponsored label
    (r"(?im)^[^\S\r\n]*sponsored[^\S\r\n]*$", "standalone_sponsored_label", "explicit_tag"),
    (r"(?i)\[\s*sponsored\s*\]", "bracket_sponsored", "explicit_tag"),
]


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
    if not norm_txt and not url:
        return False, [], None, None

    # Exclude multi-story daily news digest roundups that mention [Ad] in sub-links
    if re.search(r"(?i)\bgood\s+morning!\s+here\s+are\s+some\s+stories\b", norm_txt):
        return False, [], None, None

    combined_target = f"{norm_txt}\n{url or ''}"

    detected_sponsors: List[str] = []
    matched_evidences: List[str] = []
    primary_disclosure_type: Optional[str] = None

    for pattern, rule_name, disc_type in COMMERCIAL_PATTERNS:
        match = re.search(pattern, combined_target)
        if match:
            # If rule captures a sponsor candidate group, verify candidate is a valid sponsor
            captured_sp = None
            if match.groups() and match.group(1):
                raw_cand = match.group(1)
                valid_parts = split_multiple_sponsors(raw_cand)
                if valid_parts:
                    captured_sp = valid_parts
                    for sp in valid_parts:
                        if sp not in detected_sponsors:
                            detected_sponsors.append(sp)
                elif rule_name in ("presented_by", "brought_to_you_by", "sponsored_by"):
                    # If the candidate was rejected as non-commercial noise, skip this rule
                    continue

            if not primary_disclosure_type:
                primary_disclosure_type = disc_type
            matched_text = match.group(0).strip()
            matched_evidences.append(matched_text)

    is_sponsored = len(matched_evidences) > 0
    evidence_str = " | ".join(matched_evidences) if matched_evidences else None

    # Contextual sponsor recovery for verified ad tags (e.g. Mothership [Ad] or 8days advertorial)
    if is_sponsored and not detected_sponsors:
        # ScamShield check
        if re.search(r"(?i)\bscamshield\b", combined_target):
            detected_sponsors.append("ScamShield")
            matched_evidences.append("Explicit ScamShield helpline / campaign reference")
        # PUB Flood Alerts check
        elif re.search(r"(?i)\bpub\s+flood\s+alerts\b|pub\.gov\.sg|pubfloodalerts", combined_target):
            detected_sponsors.append("PUB, Singapore's National Water Agency")
            matched_evidences.append("PUB Flood Alerts campaign reference")
        # Kallang Wave Mall check
        elif re.search(r"(?i)\bkallang\s+wave\s+mall\b", combined_target):
            detected_sponsors.append("Kallang Wave Mall")
            matched_evidences.append("Kallang Wave Mall advertorial campaign reference")
        # Health Promotion Board check
        elif re.search(r"(?i)\bhealth\s+promotion\s+board\b|\bhpb\b|healthy\s*365", combined_target):
            detected_sponsors.append("Health Promotion Board")
            matched_evidences.append("Health Promotion Board campaign reference")
        # Four Star mattress check
        elif re.search(r"(?i)\bfour\s+star\b", combined_target):
            detected_sponsors.append("Four Star Industries")
            matched_evidences.append("Four Star mattress campaign reference")
        # TK TrichoKare check
        elif re.search(r"(?i)\btrichokare\b", combined_target):
            detected_sponsors.append("TK TrichoKare")
            matched_evidences.append("TK TrichoKare hair care campaign reference")
        # Schroders Wealth Management check
        elif re.search(r"(?i)\bschroders\b", combined_target):
            detected_sponsors.append("Schroders Wealth Management")
            matched_evidences.append("Schroders Wealth Management campaign reference")
        # City Square Mall check
        elif re.search(r"(?i)\bcity\s+square\s+mall\b", combined_target):
            detected_sponsors.append("City Square Mall")
            matched_evidences.append("City Square Mall campaign reference")
        # Northpoint City check
        elif re.search(r"(?i)\bnorthpoint\s+city\b", combined_target):
            detected_sponsors.append("Northpoint City")
            matched_evidences.append("Northpoint City campaign reference")
        # Eastpoint Mall check
        elif re.search(r"(?i)\beastpoint\s+mall\b", combined_target):
            detected_sponsors.append("Eastpoint Mall")
            matched_evidences.append("Eastpoint Mall campaign reference")
        # Amazon check
        elif re.search(r"(?i)\bamazon\b", combined_target):
            detected_sponsors.append("Amazon")
            matched_evidences.append("Amazon campaign reference")
        # CapitaLand Malls check
        elif re.search(r"(?i)\bcapitaland\b", combined_target):
            detected_sponsors.append("CapitaLand Malls")
            matched_evidences.append("CapitaLand campaign reference")
        # Keppel Electric check
        elif re.search(r"(?i)\bkeppel\s+electric\b", combined_target):
            detected_sponsors.append("Keppel Electric")
            matched_evidences.append("Keppel Electric campaign reference")
        # Ministry of Law check
        elif re.search(r"(?i)\bministry\s+of\s+law\b", combined_target):
            detected_sponsors.append("Ministry of Law")
            matched_evidences.append("Ministry of Law branded content reference")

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
            else:
                # BigQuery fallback lookup for known canonical article sponsor
                try:
                    from pipeline.database import get_bigquery_client
                    from pipeline import config
                    from google.cloud import bigquery
                    bq = get_bigquery_client()
                    q = f"""
                    SELECT sponsors_raw FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`
                    WHERE content_url = @u OR native_url = @u
                    LIMIT 1
                    """
                    job_cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("u", "STRING", resolved)])
                    rows = list(bq.query(q, job_config=job_cfg).result())
                    if rows and rows[0].sponsors_raw:
                        matched_sponsors = list(rows[0].sponsors_raw)
                        rec["sponsors_raw"] = matched_sponsors
                        rec["raw_sponsors"] = matched_sponsors
                        url_to_sponsors[clean_cand] = matched_sponsors
                        enriched_count += 1
                        logger.info(f"Enriched Telegram post {rec.get('record_id')} from BQ with sponsors {matched_sponsors}")
                        break
                except Exception:
                    pass

    return enriched_count
