"""Supplementary Huginn BigQuery sponsored-content discovery for BIM Ingestion.

Reads Huginn article inventories strictly as a read-only input, compares URLs against
existing BIM records and human deletion tombstones, screens candidates using
publisher-specific disclosure conventions and tiered verification (Tier 1 explicit
disclosure -> Tier 2 bounded HTTP/metadata -> Tier 3 bounded Vertex AI Gemini +
Google Search Grounding), and outputs standard BIM `sponsors` rows.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

import httpx

from config import (
    DEFAULT_PROJECT_ID,
    SGT_TZ,
    parse_timestamp,
    to_utc_iso,
)
from website_pipeline import stable_website_record_id


def clean_text(val: Any, max_len: int = 1000) -> str:
    if val is None:
        return ""
    s = re.sub(r"\s+", " ", str(val)).strip()
    return s[:max_len]


def to_utc_timestamp_str(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SGT_TZ)
    return to_utc_iso(dt) or dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

# Enforced BIM V2.2 retention boundary: 2026-01-01 00:00:00 Asia/Singapore
INGESTION_CUTOFF_UTC = datetime(2025, 12, 31, 16, 0, 0, tzinfo=timezone.utc)

DEFAULT_HUGINN_DATASET = os.environ.get("BIM_HUGINN_DATASET", "huginn_social_monitoring")
DEFAULT_HUGINN_TABLE = os.environ.get("BIM_HUGINN_TABLE", "mastertable_articles")
DEFAULT_HUGINN_POSTS_TABLE = os.environ.get("BIM_HUGINN_POSTS_TABLE", "mastertable_posts")
DEFAULT_HUGINN_CLUSTERS_DATASET = os.environ.get("BIM_HUGINN_CLUSTERS_DATASET", "episode")
DEFAULT_HUGINN_CLUSTERS_TABLE = os.environ.get("BIM_HUGINN_CLUSTERS_TABLE", "clusters")
DEFAULT_HUGINN_LOOKBACK_DAYS = int(os.environ.get("BIM_HUGINN_LOOKBACK_DAYS", "0"))
DEFAULT_MAX_TIER2_FETCHES = int(os.environ.get("BIM_HUGINN_MAX_TIER2", "30"))
DEFAULT_MAX_TIER3_CALLS = int(os.environ.get("BIM_HUGINN_MAX_TIER3", "8"))

# Strictly scoped to BIM's 9 monitored website publishers
HUGINN_PUBLISHER_MAP: Dict[str, str] = {
    "straitstimes": "The Straits Times",
    "the straits times": "The Straits Times",
    "thestraitstimes": "The Straits Times",
    "straits_times": "The Straits Times",
    "cna": "CNA",
    "channel newsasia": "CNA",
    "channelnewsasia": "CNA",
    "mothership": "Mothership",
    "mothershipsg": "Mothership",
    "mothership.sg": "Mothership",
    "asiaone": "AsiaOne",
    "asiaonecom": "AsiaOne",
    "mustsharenews": "MustShareNews",
    "must share news": "MustShareNews",
    "businesstimes": "The Business Times",
    "the business times": "The Business Times",
    "thebusinesstimes": "The Business Times",
    "ricemedia": "RICE Media",
    "rice media": "RICE Media",
    "ricemediasg": "RICE Media",
    "vulcanpost": "Vulcan Post",
    "vulcan post": "Vulcan Post",
    "8days": "8days",
    "8dayssg": "8days",
}

ALLOWED_PUBLISHER_HOSTS: Dict[str, Tuple[str, ...]] = {
    "The Straits Times": ("straitstimes.com",),
    "CNA": ("channelnewsasia.com",),
    "Mothership": ("mothership.sg",),
    "AsiaOne": ("asiaone.com",),
    "MustShareNews": ("mustsharenews.com",),
    "The Business Times": ("businesstimes.com.sg",),
    "RICE Media": ("ricemedia.co",),
    "Vulcan Post": ("vulcanpost.com",),
    "8days": ("8days.sg",),
}

# Tracking/session query params to strip while preserving article-identifying params
TRACKING_QUERY_PARAMS: Set[str] = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "source",
    "icid",
    "cid",
    "spm",
    "ns_mchannel",
    "ns_source",
    "ns_campaign",
    "ns_linkname",
    "ns_fee",
    "__twitter_impression",
    "outputtype",
    "amp",
    "guccounter",
    "guce_referrer",
    "guce_referrer_sig",
    "_ga",
    "sr_share",
    "s",
}

# Pre-screen regex for SQL-side candidate narrowing (strictly bounded; does not treat all matches as sponsored)
SQL_DISCLOSURE_PRESCREEN_REGEX = (
    r"(?i)(?:"
    r"/(?:brand-?studio|brand-?insider|branded-content|branded|advertorial|partner-?content|sponsored)/"
    r"|brand\s+studio|brand\s+insider|brand\s+newsroom"
    r"|branded\s+content|branded\s+article|sponsored\s+content|sponsored\s+article"
    r"|paid\s+post|paid\s+partnership|advertorial|advertisement\s+feature|partner\s+content"
    r"|brought\s+to\s+you\s+in\s+collaboration\s+with|brought\s+to\s+you\s+by"
    r"|produced\s+in\s+partnership\s+with|written\s+in\s+partnership\s+with"
    r"|in\s+partnership\s+with|sponsored\s+by"
    r"|see\s+more\s+on\s+[^\n]+\s+branded\s+content"
    r")"
)

# Tier 1 explicit disclosure rules (high-precision published disclosures, avoiding prose false positives)
_URL_SPONSORED_PATH_RE = re.compile(
    r"/(?:brand-?studio|brand-?insider|branded-content|advertorial|partner-?content|sponsored)(?:/|$|-)",
    re.I,
)
_BYLINE_SPONSORED_RE = re.compile(
    r"\b(?:brand\s+studio|brand\s+newsroom|branded\s+content|partner\s+content|sponsored\s+content|advertorial)\b",
    re.I,
)
_BODY_LEAD_DISCLOSURE_RE = re.compile(
    r"^\s*(?:Branded\s+Content|SPONSORED\s+CONTENT|Advertorial|Advertisement\s+Feature|Paid\s+Post|Paid\s+Partnership|Partner\s+Content)\b",
    re.I,
)
_BODY_CLOSING_EXPLICIT_RE = re.compile(
    r"(?i)(?:"
    r"this(?:(?:\s+[^\n.]{1,50})?[\s-]+)(?:branded|sponsored)\s+article\b"
    r"|this\s+(?:article|post|story|feature|episode|video|content)\s+(?:is|was)\s+"
    r"(?:brought\s+to\s+you|produced|created|written|published|sponsored|presented)"
    r"(?:\s+in\s+(?:partnership|collaboration)\s+with|\s+by|\s+for)\b"
    r"|this\s+(?:branded\s+content|sponsored\s+(?:article|post|content)|paid\s+post|advertorial|advertisement\s+feature)\s+(?:is|was)\b"
    r"|\n\s*in\s+partnership\s+with\s+[A-Z0-9][^\n]{1,90}"
    r"|\n\s*see\s+more\s+on\s*\n(?:[^\n]+\n){0,5}\s*branded\s+content\b"
    r")"
)
_MSNEWS_BRANDED_TAG_RE = re.compile(r"(?m)^\s*Branded\s*$")
_STRUCTURED_HTML_SPONSOR_RE = re.compile(
    r'(?i)(?:'
    r'tag:straitstimes-keywords@sph\.com\.sg,2022:branded-content'
    r'|straitstimes\.com/tags/branded-content'
    r'|channelnewsasia\.com/brand-studio/'
    r'|"isSponsored"\s*:\s*true'
    r'|"articleSection"\s*:\s*"[^"]*(?:Brand\s*Studio|Branded\s*Content|Partner\s*Content|Sponsored|Advertorial)[^"]*"'
    r'|class="[^"]*\b(?:sponsored-badge|branded-content-badge|paid-post-badge)\b[^"]*"'
    r')'
)

# Weak / ambiguous hints that warrant Tier 2 / Tier 3 verification rather than blind Tier 1 ingestion
_WEAK_SPONSOR_HINT_RE = re.compile(
    r"(?i)(?:"
    r"\badvertorial\b|\bpaid\s+post\b|\bpaid\s+partnership\b|\bpartner\s+content\b"
    r"|\bsponsored\s+(?:by|content|article|post)\b"
    r"|\bbrought\s+to\s+you\s+(?:by|in\s+partnership\s+with|in\s+collaboration\s+with)\b"
    r"|\bpresented\s+in\s+partnership\s+with\b"
    r")"
)

_NON_EDITORIAL_PARTNER_NOISE_RE = re.compile(
    r"(?i)^(?:hardwarezone|the\s+straits\s+times|st\s+brand\s+studio|cna\s+brand\s+studio|"
    r"mothership|asiaone|mustsharenews|sph\s+media(?:\s+limited)?|produced\s+by|written\s+by|"
    r"photos?\b.*|videos?\b.*|images?\b.*|credits?\b.*|our|us|the|a|an|this)$"
)

# Explicit social post sponsorship cue regex (conservative syntax to preserve organic vs sponsored separation)
_SOCIAL_EXPLICIT_DISCLOSURE_RE = re.compile(
    r"(?i)(?:^|\n|\(|\[|\.\s+|!\s+)(?:"
    r"brought\s+to\s+you\s+(?:in\s+(?:partnership|collaboration)\s+with|by)"
    r"|sponsored\s+by"
    r"|presented\s+by"
    r"|paid\s+partnership(?:\s+with)?"
    r"|in\s+partnership\s+with"
    r"|in\s+collaboration\s+with"
    r"|in\s+association\s+with"
    r"|this\s+(?:post|article|story|series|feature|video|episode)\s+(?:is|was)\s+"
    r"(?:brought\s+to\s+you\s+(?:in\s+(?:partnership|collaboration)\s+with|by)|"
    r"(?:produced|created|written|published|sponsored|presented)\s+(?:in\s+(?:partnership|collaboration)\s+with|by))"
    r")\s+(?:the\s+)?([^\n\r\)\]]{2,90})"
)

_URL_IN_TEXT_RE = re.compile(r"https?://[^\s,\)\]>\"'\\]+", re.I)

_HOST_TO_PUBLISHER: Tuple[Tuple[str, str], ...] = tuple(
    (dom, pub)
    for pub, doms in ALLOWED_PUBLISHER_HOSTS.items()
    for dom in doms
)


def map_huginn_publisher(raw_publisher: Optional[str]) -> Optional[str]:
    """Map raw Huginn publisher identifier to canonical BIM monitored publisher name."""
    if not raw_publisher:
        return None
    key = re.sub(r"\s+", " ", str(raw_publisher).strip().lower())
    return HUGINN_PUBLISHER_MAP.get(key)


def normalize_headline_key(headline: Optional[str]) -> str:
    if not headline:
        return ""
    s = re.sub(r"[^\w\s]", " ", str(headline).lower())
    return re.sub(r"\s+", " ", s).strip()


def canonicalize_huginn_url(raw_url: Optional[str]) -> str:
    """Normalize article URL across protocol, mobile/AMP hosts, trailing slashes, and tracking params."""
    if not raw_url or not isinstance(raw_url, str):
        return ""
    u = raw_url.strip()
    u = re.sub(r'[\s,\)\]>"\';\.]+$', '', u)
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    elif not re.match(r"^https?://", u, flags=re.I):
        return ""

    parsed = urllib.parse.urlparse(u)
    host = (parsed.netloc or "").lower().strip()
    if not host:
        return ""
    if ":" in host:
        host = host.split(":", 1)[0]

    for prefix in ("www.", "m.", "mobile.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix):]

    path = re.sub(r"/+", "/", parsed.path or "/").rstrip("/") or "/"
    if path.lower().endswith("/amp") and len(path) > 4:
        path = path[:-4] or "/"
    elif path.lower().endswith(".amp"):
        path = path[:-4] or "/"
    path = path.rstrip("/") or "/"

    kept_params: List[Tuple[str, str]] = []
    if parsed.query:
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
            kl = k.lower().strip()
            if not kl or kl.startswith("utm_") or kl in TRACKING_QUERY_PARAMS:
                continue
            kept_params.append((k, v))
    kept_params.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    query_str = urllib.parse.urlencode(kept_params)

    return urllib.parse.urlunparse(("https", host, path, "", query_str, ""))


def url_path_key(raw_or_canon_url: Optional[str]) -> Optional[Tuple[str, str]]:
    """Return (host, path) without query parameters to detect uncertain duplicate variants."""
    canon = canonicalize_huginn_url(raw_or_canon_url)
    if not canon:
        return None
    p = urllib.parse.urlparse(canon)
    if not p.netloc or not p.path or p.path == "/":
        return None
    return (p.netloc, p.path)


def _is_public_publisher_url(url: str, publisher: Optional[str] = None) -> bool:
    """SSRF defense-in-depth: allow only public http/https URLs matching monitored publisher domains."""
    try:
        p = urllib.parse.urlparse(url)
    except Exception:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    if publisher and publisher in ALLOWED_PUBLISHER_HOSTS:
        allowed = ALLOWED_PUBLISHER_HOSTS[publisher]
        if not any(host == d or host.endswith("." + d) for d in allowed):
            return False
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False
    except Exception:
        return False
    return True


def _clean_sponsor_candidate(name: str) -> str:
    s = re.sub(r"\s+", " ", (name or "").strip())
    # Drop balanced-broken trailing open paren fragments like "Ministry of Digital Development and Information (MDDI"
    if "(" in s and ")" not in s:
        s = s.split("(", 1)[0].strip()
    s = re.sub(r"^(?:the)\s+(?=[A-Z0-9])", "", s)
    if s.startswith("@"):
        s = s[1:].strip()
    # Strip trailing or inline hashtags like #sp, #ad
    s = re.sub(r"#\w+", "", s).strip()
    s = s.strip(" \t\r\n.,;:!?'\"()[]")
    if not s or len(s) < 2 or len(s) > 100:
        return ""
    if _NON_EDITORIAL_PARTNER_NOISE_RE.match(s):
        return ""
    return s


def match_monitored_publisher_from_url(raw_url: Optional[str]) -> Optional[str]:
    """Return canonical BIM publisher name if URL host belongs to a monitored editorial site (excluding CDN static hosts)."""
    canon = canonicalize_huginn_url(raw_url)
    if not canon:
        return None
    host = (urllib.parse.urlparse(canon).netloc or "").lower()
    if not host or host.startswith("static.") or host.startswith("img.") or host.startswith("cdn."):
        return None
    for dom, pub in _HOST_TO_PUBLISHER:
        if host == dom or host.endswith("." + dom):
            return pub
    return None


def extract_social_post_publisher_links(post_rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Build URL relationship & explicit sponsorship hint indexes from Huginn social post rows."""
    social_link_index: Dict[str, Dict[str, Any]] = {}
    social_url_sponsor_hints: Dict[str, Dict[str, Any]] = {}
    matched_posts = 0
    sponsored_posts = 0

    for row in post_rows:
        media_str = str(row.get("media_urls") or "")
        caption_str = str(row.get("caption") or "")
        post_url_str = str(row.get("url") or "")
        raw_urls = _URL_IN_TEXT_RE.findall(f"{media_str} {caption_str} {post_url_str}")

        linked_pub_urls: List[Tuple[str, str]] = []
        seen_cu: Set[str] = set()
        for raw_u in raw_urls:
            cu = canonicalize_huginn_url(raw_u)
            if not cu or cu in seen_cu:
                continue
            pub = match_monitored_publisher_from_url(cu)
            if pub:
                seen_cu.add(cu)
                linked_pub_urls.append((cu, pub))
        if not linked_pub_urls:
            continue

        matched_posts += 1
        platform = clean_text(row.get("social_platform"), max_len=40) or "social"
        account = clean_text(row.get("profile"), max_len=100)
        post_id = clean_text(row.get("post_id"), max_len=120)
        headline = clean_text(row.get("article_headline"), max_len=300)
        post_time = parse_timestamp(row.get("post_time") or row.get("discovered_at"))

        extracted_sponsors: List[str] = []
        cue_evidence = ""
        for m in _SOCIAL_EXPLICIT_DISCLOSURE_RE.finditer(caption_str):
            raw_sp = m.group(1).strip()
            # Cut off trailing social sentence tails if present
            raw_sp = re.split(r"\.\s+(?:Read|Find|Learn|Click|More|Watch|See)\b|[!?]", raw_sp, maxsplit=1)[0]
            cleaned = _clean_sponsor_candidate(raw_sp)
            if cleaned and cleaned.lower() not in {x.lower() for x in extracted_sponsors}:
                extracted_sponsors.append(cleaned)
                if not cue_evidence:
                    cue_evidence = clean_text(m.group(0), max_len=160)

        is_explicit_sponsored = bool(extracted_sponsors)
        if is_explicit_sponsored:
            sponsored_posts += 1

        primary_cu, primary_pub = linked_pub_urls[0]
        for cu, pub in [(primary_cu, primary_pub)]:
            entry = social_link_index.setdefault(
                cu,
                {
                    "url": cu,
                    "publisher": pub,
                    "post_count": 0,
                    "sponsored_post_count": 0,
                    "organic_post_count": 0,
                    "platforms": [],
                    "accounts": [],
                    "post_ids": [],
                    "headline": headline,
                    "published_at": post_time,
                },
            )
            entry["post_count"] += 1
            if is_explicit_sponsored:
                entry["sponsored_post_count"] += 1
            else:
                entry["organic_post_count"] += 1
            if platform and platform not in entry["platforms"]:
                entry["platforms"].append(platform)
            if account and account not in entry["accounts"]:
                entry["accounts"].append(account)
            if post_id and post_id not in entry["post_ids"] and len(entry["post_ids"]) < 10:
                entry["post_ids"].append(post_id)
            if headline and not entry["headline"]:
                entry["headline"] = headline
            if post_time and (entry["published_at"] is None or post_time < entry["published_at"]):
                entry["published_at"] = post_time

            if is_explicit_sponsored:
                hint = social_url_sponsor_hints.setdefault(
                    cu,
                    {
                        "url": cu,
                        "publisher": pub,
                        "sponsors": [],
                        "platforms": [],
                        "accounts": [],
                        "post_ids": [],
                        "headline": headline,
                        "published_at": post_time,
                        "sample_evidence": cue_evidence,
                    },
                )
                for sp in extracted_sponsors:
                    if sp.lower() not in {x.lower() for x in hint["sponsors"]}:
                        hint["sponsors"].append(sp)
                if platform and platform not in hint["platforms"]:
                    hint["platforms"].append(platform)
                if account and account not in hint["accounts"]:
                    hint["accounts"].append(account)
                if post_id and post_id not in hint["post_ids"] and len(hint["post_ids"]) < 10:
                    hint["post_ids"].append(post_id)

    return {
        "social_link_index": social_link_index,
        "social_url_sponsor_hints": social_url_sponsor_hints,
        "matched_posts": matched_posts,
        "sponsored_posts": sponsored_posts,
    }


def extract_sponsors_from_disclosure(
    *,
    body_text: str = "",
    headline: str = "",
    url: str = "",
) -> List[str]:
    """Extract clean sponsor name(s) strictly from explicit publisher disclosure sentences."""
    candidates: List[str] = []
    text = str(body_text or "")

    patterns = [
        # "This article was produced in partnership with SMRT."
        re.compile(
            r"(?im)\bthis\s+(?:article|post|story|feature|branded\s+content|content)\s+(?:is|was)\s+"
            r"(?:brought\s+to\s+you\s+(?:in\s+(?:partnership|collaboration)\s+with|by)|"
            r"(?:produced|created|written|published|sponsored|presented)\s+(?:in\s+(?:partnership|collaboration)\s+with|by))"
            r"\s+(?:the\s+)?([A-Z0-9][^\n.!?]{1,90})"
        ),
        # "This Home Team-branded article..." / "This Coffee Bean-branded article..."
        re.compile(
            r"(?i)\bthis\s+([A-Z0-9][A-Za-z0-9&'’.\s-]{1,60}?)-branded\s+article\b"
        ),
        # "This branded article by Nescafé Singapore made..." / "This branded article is brought to you by McDonald's."
        re.compile(
            r"(?i)\bthis\s+(?:branded|sponsored)\s+article\s+"
            r"(?:(?:is|was)\s+brought\s+to\s+you\s+by|by)\s+"
            r"(?:the\s+)?(.+?)(?=\s+(?:made|makes|left|got|had|has|wants|inspired|reminded)\b|[.!?\n]|$)"
        ),
        # Footer line: "In partnership with Best Denki" / "Brought to you by AIC"
        re.compile(
            r"(?im)^\s*(?:in\s+partnership\s+with|in\s+collaboration\s+with|brought\s+to\s+you\s+by|sponsored\s+by|presented\s+by)\s+"
            r"(?:the\s+)?([A-Z0-9][^\n.!|]{1,90})\s*$"
        ),
    ]

    for pat in patterns:
        for m in pat.finditer(text):
            raw_sp = m.group(1)
            # Split explicit multi-sponsor attribution using ', ' / ' and ' ONLY inside attribution clauses?
            # Preserve compound names conservatively as a single raw string if ambiguous, or split clear ';'.
            for part in re.split(r"\s*[;|]\s*", raw_sp):
                cleaned = _clean_sponsor_candidate(part)
                if cleaned and cleaned.lower() not in {c.lower() for c in candidates}:
                    candidates.append(cleaned)

    return candidates


def evaluate_tier1_disclosure(row: Dict[str, Any]) -> Tuple[bool, str, List[str]]:
    """Tier 1 check: determine whether Huginn row carries an explicit sponsorship disclosure.

    Returns (is_explicit, evidence_reason, extracted_sponsors).
    """
    url = str(row.get("url") or "")
    byline = str(row.get("byline") or "")
    headline = str(row.get("headline") or "")
    body_text = str(row.get("body_text") or "")
    raw_html = str(row.get("raw_html") or "")
    publisher = str(row.get("canonical_publisher") or "")

    reasons: List[str] = []
    if _URL_SPONSORED_PATH_RE.search(url):
        reasons.append("url_disclosure_path")
    if _BYLINE_SPONSORED_RE.search(byline):
        reasons.append("byline_disclosure")
    if _BODY_LEAD_DISCLOSURE_RE.search(body_text):
        reasons.append("body_lead_disclosure")
    if _BODY_CLOSING_EXPLICIT_RE.search(body_text):
        reasons.append("body_closing_disclosure")
    if publisher == "MustShareNews" and _MSNEWS_BRANDED_TAG_RE.search(body_text[:400]):
        reasons.append("msnews_branded_tag")
    if raw_html and _STRUCTURED_HTML_SPONSOR_RE.search(raw_html):
        reasons.append("structured_html_metadata")

    if reasons:
        sponsors = extract_sponsors_from_disclosure(
            body_text=body_text,
            headline=headline,
            url=url,
        )
        return True, ",".join(reasons), sponsors

    return False, "", []


def _parse_html_verification(html_text: str, final_url: str) -> Dict[str, Any]:
    """Parse canonical URL, published_at, title, section, and disclosure signals from fetched HTML."""
    canon_match = re.search(
        r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
        html_text,
        flags=re.I,
    )
    canon_href = canon_match.group(1).strip() if canon_match else final_url
    pub_time = None
    m_pub = re.search(
        r'<meta[^>]+(?:property|name)=["\']article:published_time["\'][^>]+content=["\']([^"\']+)["\']',
        html_text,
        flags=re.I,
    )
    if m_pub:
        pub_time = parse_timestamp(m_pub.group(1).strip())
    if not pub_time:
        m_ld_date = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html_text, flags=re.I)
        if m_ld_date:
            pub_time = parse_timestamp(m_ld_date.group(1).strip())

    stripped = re.sub(r"<script[^>]*>.*?</script>", " ", html_text, flags=re.I | re.S)
    stripped = re.sub(r"<style[^>]*>.*?</style>", " ", stripped, flags=re.I | re.S)
    stripped = re.sub(r"<[^>]+>", "\n", stripped)
    stripped = re.sub(r"\n{2,}", "\n", stripped)

    tier1_ok, tier1_reason, sponsors = evaluate_tier1_disclosure(
        {
            "url": canon_href or final_url,
            "byline": "",
            "headline": "",
            "body_text": stripped,
            "raw_html": html_text,
            "canonical_publisher": "",
        }
    )
    return {
        "canonical_url": canon_href or final_url,
        "published_at": pub_time,
        "explicit_disclosure": tier1_ok,
        "disclosure_reason": tier1_reason,
        "sponsors": sponsors,
        "text_snippet": clean_text(stripped, max_len=2500),
    }


def tier2_verify_candidate(
    row: Dict[str, Any],
    *,
    timeout_s: float = 6.0,
    http_client: Optional[httpx.Client] = None,
) -> Dict[str, Any]:
    """Bounded Tier 2 HTTP verification for borderline Huginn candidates."""
    url = str(row.get("url") or "").strip()
    publisher = row.get("canonical_publisher")
    if not _is_public_publisher_url(url, publisher):
        return {"status": "skipped_unsafe_url"}

    own_client = http_client is None
    client = http_client or httpx.Client(timeout=timeout_s, follow_redirects=True)
    try:
        resp = client.get(
            url,
            headers={"User-Agent": "BIM-Discovery-Verifier/1.0 (+https://asiaone.com)"},
        )
        if resp.status_code in (401, 403, 429) or resp.status_code >= 400:
            return {"status": f"http_{resp.status_code}", "final_url": str(resp.url)}
        parsed = _parse_html_verification(resp.text[:350000], str(resp.url))
        parsed["status"] = "ok"
        parsed["final_url"] = str(resp.url)
        return parsed
    except Exception as exc:
        return {"status": "fetch_error", "error": str(exc)[:200]}
    finally:
        if own_client:
            client.close()


def _vertex_gemini_verify_uncertain(
    candidate: Dict[str, Any],
    *,
    project_id: str = DEFAULT_PROJECT_ID,
    location: str | None = None,
    model: str | None = None,
    timeout_s: float = 15.0,
    http_client: Optional[httpx.Client] = None,
) -> Dict[str, Any]:
    """Tier 3 verification using Vertex AI Gemini + Google Search Grounding for genuine uncertain cases."""
    import google.auth
    from google.auth.transport.requests import Request as AuthRequest

    loc = (location or os.environ.get("VERTEX_LOCATION") or "asia-southeast1").strip()
    mdl = (model or os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()

    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(AuthRequest())
    access_token = creds.token

    endpoint = (
        f"https://{loc}-aiplatform.googleapis.com/v1/projects/{project_id}/"
        f"locations/{loc}/publishers/google/models/{mdl}:generateContent"
    )
    prompt = (
        "You are verifying whether a published Singapore news/lifestyle article is genuine "
        "paid/sponsored/branded content or regular editorial journalism.\n"
        "STRICT RULES:\n"
        "- A regular article mentioning a company, product, shopping deal, event, giveaway, or "
        "how-to guide WITHOUT a commercial sponsorship disclosure is NOT_SPONSORED.\n"
        "- Classify CONFIRMED_SPONSORED ONLY when there is explicit disclosure/published evidence "
        "of paid sponsorship, branded content, advertorial, or commercial partnership.\n"
        "- Otherwise return NOT_SPONSORED or UNCERTAIN.\n"
        "Return compact JSON only with keys: decision (CONFIRMED_SPONSORED|NOT_SPONSORED|UNCERTAIN), "
        "sponsor_names (array of strings), disclosure_quote (string), evidence (string).\n\n"
        f"Publisher: {candidate.get('canonical_publisher')}\n"
        f"URL: {candidate.get('url')}\n"
        f"Headline: {candidate.get('headline')}\n"
        f"Byline: {candidate.get('byline')}\n"
        f"Snippet: {str(candidate.get('body_text') or '')[:1800]}\n"
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 400},
    }

    own_client = http_client is None
    client = http_client or httpx.Client(timeout=timeout_s)
    try:
        resp = client.post(
            endpoint,
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            json=body,
        )
        if resp.status_code >= 400:
            return {"decision": "UNCERTAIN", "error": f"vertex_http_{resp.status_code}"}
        data = resp.json()
        parts = (
            (data.get("candidates") or [{}])[0]
            .get("content", {})
            .get("parts", [])
        )
        raw_txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        m_json = re.search(r"\{.*\}", raw_txt, flags=re.S)
        if not m_json:
            return {"decision": "UNCERTAIN", "error": "unparseable_gemini_response"}
        parsed = json.loads(m_json.group(0))
        dec = str(parsed.get("decision") or "UNCERTAIN").upper().strip()
        if dec not in ("CONFIRMED_SPONSORED", "NOT_SPONSORED", "UNCERTAIN"):
            dec = "UNCERTAIN"
        sponsors = [
            _clean_sponsor_candidate(str(x))
            for x in (parsed.get("sponsor_names") or [])
            if _clean_sponsor_candidate(str(x))
        ]
        return {
            "decision": dec,
            "sponsor_names": sponsors,
            "disclosure_quote": str(parsed.get("disclosure_quote") or "")[:240],
            "evidence": str(parsed.get("evidence") or "")[:300],
        }
    except Exception as exc:
        return {"decision": "UNCERTAIN", "error": str(exc)[:200]}
    finally:
        if own_client:
            client.close()


def _job_bq_usage(job: Any) -> Dict[str, int]:
    return {
        "bytes_processed": int(getattr(job, "total_bytes_processed", 0) or 0),
        "bytes_billed": int(getattr(job, "total_bytes_billed", 0) or 0),
        "query_count": 1,
    }


def fetch_huginn_candidates_from_bq(
    bq_client: Any,
    *,
    project_id: str = DEFAULT_PROJECT_ID,
    huginn_dataset: str = DEFAULT_HUGINN_DATASET,
    huginn_table: str = DEFAULT_HUGINN_TABLE,
    window_start_utc: datetime,
    window_end_utc: datetime,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Query Huginn BigQuery inventory read-only for BIM's 9 monitored publishers.

    Queries `mastertable_articles` (which unions Huginn + client_slm publishers such as
    AsiaOne & MustShareNews) and LEFT JOINs `articles_table` for `raw_html`/`qa_status`
    disclosure metadata when present. Tracks BQ bytes processed/billed cleanly.
    """
    eff_start = max(window_start_utc, INGESTION_CUTOFF_UTC)
    start_iso = to_utc_timestamp_str(eff_start)
    end_iso = to_utc_timestamp_str(window_end_utc)
    pub_keys_sql = ", ".join(f"'{k}'" for k in sorted(HUGINN_PUBLISHER_MAP.keys()))
    table_ref = f"`{project_id}.{huginn_dataset}.{huginn_table}`"

    def _build_inv_sql(use_join_raw: bool) -> str:
        if use_join_raw:
            articles_ref = f"`{project_id}.{huginn_dataset}.articles_table`"
            from_clause = f"{table_ref} AS ma LEFT JOIN {articles_ref} AS at ON ma.article_id = at.article_id"
            alias = "ma."
            html_expr = "COALESCE(at.raw_html, '')"
            qa_expr = "at.qa_status"
            pipeline_expr = "ma.pipeline_source"
        else:
            from_clause = f"{table_ref}"
            alias = ""
            has_raw = huginn_table == "articles_table"
            html_expr = "COALESCE(raw_html, '')" if has_raw else "''"
            qa_expr = "qa_status" if has_raw else "CAST(NULL AS STRING)"
            pipeline_expr = "pipeline_source" if huginn_table == "mastertable_articles" else "'articles_table'"

        return f"""
        SELECT
          {alias}url AS url,
          {alias}publisher AS publisher,
          {alias}headline AS headline,
          {alias}byline AS byline,
          {pipeline_expr} AS pipeline_source,
          SAFE_CAST({alias}published_at AS TIMESTAMP) AS published_at,
          SAFE_CAST({alias}discovered_at AS TIMESTAMP) AS discovered_at,
          {qa_expr} AS qa_status,
          LEFT(COALESCE({alias}body_text, ''), 1600) AS body_head,
          RIGHT(COALESCE({alias}body_text, ''), 1200) AS body_tail,
          REGEXP_CONTAINS(
            CONCAT(COALESCE({alias}url, ''), '\\n', COALESCE({alias}headline, ''), '\\n', COALESCE({alias}byline, ''), '\\n', COALESCE({alias}body_text, '')),
            r'{SQL_DISCLOSURE_PRESCREEN_REGEX}'
          ) AS text_signal,
          REGEXP_CONTAINS(
            {html_expr},
            r'(?i)(?:tag:straitstimes-keywords@sph\\.com\\.sg,2022:branded-content|straitstimes\\.com/tags/branded-content|channelnewsasia\\.com/brand-studio/|"isSponsored":\\s*true|advertorial)'
          ) AS html_signal,
          REGEXP_EXTRACT_ALL(
            {html_expr},
            r'(?i)(?:tag:straitstimes-keywords@sph\\.com\\.sg,2022:branded-content|straitstimes\\.com/tags/branded-content|channelnewsasia\\.com/brand-studio/|"isSponsored":\\s*true|"articleSection":\\s*"[^"]+")'
          ) AS html_tags
        FROM {from_clause}
        WHERE LOWER(TRIM(COALESCE({alias}publisher, ''))) IN ({pub_keys_sql})
          AND COALESCE(SAFE_CAST({alias}published_at AS TIMESTAMP), SAFE_CAST({alias}discovered_at AS TIMESTAMP)) >= TIMESTAMP('{start_iso}')
          AND COALESCE(SAFE_CAST({alias}published_at AS TIMESTAMP), SAFE_CAST({alias}discovered_at AS TIMESTAMP)) <  TIMESTAMP('{end_iso}')
        """

    source_used = huginn_table
    try:
        inv_sql = _build_inv_sql(huginn_table == "mastertable_articles")
        job = bq_client.query(inv_sql)
        rows_iter = job.result()
    except Exception:
        if huginn_table != "mastertable_articles":
            raise
        inv_sql = _build_inv_sql(False)
        job = bq_client.query(inv_sql)
        rows_iter = job.result()
        source_used = f"{huginn_table}(standalone)"

    rows = [dict(r) for r in rows_iter]
    meta: Dict[str, Any] = {"sql_rows_returned": len(rows), "source_used": source_used}
    meta.update(_job_bq_usage(job))
    return rows, meta


def fetch_huginn_social_url_links_from_bq(
    bq_client: Any,
    *,
    project_id: str = DEFAULT_PROJECT_ID,
    huginn_dataset: str = DEFAULT_HUGINN_DATASET,
    posts_table: str = DEFAULT_HUGINN_POSTS_TABLE,
    window_start_utc: datetime,
    window_end_utc: datetime,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Query Huginn's read-only `mastertable_posts` view for social post -> publisher URL links."""
    eff_start = max(window_start_utc, INGESTION_CUTOFF_UTC)
    start_iso = to_utc_timestamp_str(eff_start)
    end_iso = to_utc_timestamp_str(window_end_utc)
    table_ref = f"`{project_id}.{huginn_dataset}.{posts_table}`"
    sql = f"""
    SELECT
      post_id,
      social_platform,
      profile,
      SAFE_CAST(post_time AS TIMESTAMP) AS post_time,
      SAFE_CAST(discovered_at AS TIMESTAMP) AS discovered_at,
      LEFT(COALESCE(caption, ''), 1600) AS caption,
      LEFT(COALESCE(media_urls, ''), 1200) AS media_urls,
      LEFT(COALESCE(url, ''), 600) AS url,
      article_headline,
      pipeline_source
    FROM {table_ref}
    WHERE COALESCE(SAFE_CAST(post_time AS TIMESTAMP), SAFE_CAST(discovered_at AS TIMESTAMP)) >= TIMESTAMP('{start_iso}')
      AND COALESCE(SAFE_CAST(post_time AS TIMESTAMP), SAFE_CAST(discovered_at AS TIMESTAMP)) <  TIMESTAMP('{end_iso}')
      AND (
        REGEXP_CONTAINS(COALESCE(media_urls, ''), r'https?://')
        OR REGEXP_CONTAINS(COALESCE(caption, ''), r'https?://')
      )
    """
    job = bq_client.query(sql)
    rows = [dict(r) for r in job.result()]
    meta: Dict[str, Any] = {"social_rows_returned": len(rows)}
    meta.update(_job_bq_usage(job))
    return rows, meta


def fetch_huginn_clusters_from_bq(
    bq_client: Any,
    *,
    project_id: str = DEFAULT_PROJECT_ID,
    clusters_dataset: str = DEFAULT_HUGINN_CLUSTERS_DATASET,
    clusters_table: str = DEFAULT_HUGINN_CLUSTERS_TABLE,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Query Huginn's read-only `episode.clusters` table for co-clustered articles and posts."""
    table_ref = f"`{project_id}.{clusters_dataset}.{clusters_table}`"
    sql = f"""
    SELECT
      episode_id,
      episode_title,
      posts,
      articles
    FROM {table_ref}
    WHERE ARRAY_LENGTH(posts) > 0 AND ARRAY_LENGTH(articles) > 0
    """
    job = bq_client.query(sql)
    rows = [dict(r) for r in job.result()]
    meta: Dict[str, Any] = {"cluster_rows_returned": len(rows)}
    meta.update(_job_bq_usage(job))
    return rows, meta


_URL_IN_TEXT_RE = re.compile(r"https?://[^\s,\)\]>\"'\\]+", re.I)
_SPONSOR_DISCLOSURE_CUES_RE = re.compile(
    r"(?i)(?:"
    r"#sp\b|#sponsored\b|#ad\b|#advertorial\b|#paidpartnership\b"
    r"|paid\s+partnership|sponsored\s+by|sponsored\s+content|sponsored\s+article"
    r"|advertorial|advertisement\s+feature|partner\s+content"
    r"|brought\s+to\s+you\s+in\s+collaboration\s+with|brought\s+to\s+you\s+by"
    r"|produced\s+in\s+partnership\s+with|written\s+in\s+partnership\s+with"
    r"|in\s+partnership\s+with|brand\s+studio|brand\s+insider|brand\s+newsroom"
    r")"
)


def validate_article_post_relationship(
    *,
    post: Dict[str, Any],
    article: Dict[str, Any],
    article_sponsors: List[str],
) -> Tuple[bool, str, str]:
    """Validate whether a co-clustered social post genuinely promotes or corresponds to a sponsored article.

    Returns (is_valid, discovery_method, evidence_note).

    Preferred evidence:
    - Post caption explicitly references the publisher article URL or canonical path key.
    - Expanded or direct social destination URL matches article URL.

    Inferred evidence (must have verified sponsor or disclosure match):
    - Post publisher matches article publisher, AND
      (post caption explicitly mentions an article sponsor, contains explicit sponsorship disclosure,
       or contains the distinctive campaign headline).

    Inferred evidence alone (broad episode co-clustering) without link or disclosure/sponsor match
    does NOT establish sponsorship and returns False to prevent ingesting organic editorial posts.
    """
    p_caption = clean_text(post.get("caption") or "", max_len=50000)
    art_url = str(article.get("content_url") or "").strip()
    art_canon = canonicalize_huginn_url(art_url)
    art_pk = url_path_key(art_url)
    art_pub = str(article.get("publisher") or "").strip().lower()
    art_title = str(article.get("title") or "").strip()

    p_pub_mapped = (map_huginn_publisher(post.get("publisher") or post.get("profile")) or str(post.get("publisher") or post.get("profile") or "")).strip().lower()
    art_pub_mapped = (map_huginn_publisher(art_pub) or art_pub).strip().lower()

    # 1. Preferred Deterministic Evidence: Explicit Article URL in Caption, Media URLs, or Post URL
    found_urls = _URL_IN_TEXT_RE.findall(p_caption)
    p_raw_url = str(post.get("url") or "").strip()
    if p_raw_url:
        found_urls.append(p_raw_url)
    p_media_urls = str(post.get("media_urls") or "").strip()
    if p_media_urls:
        found_urls.extend(_URL_IN_TEXT_RE.findall(p_media_urls))

    for u in found_urls:
        cu = canonicalize_huginn_url(u)
        pk = url_path_key(u)
        if (art_canon and cu == art_canon) or (art_pk and pk == art_pk):
            return True, "EXPLICIT_URL", "Post explicitly contains article URL"

    # 2. Verified Inferred Evidence: Same publisher + verified sponsor mention or sponsorship disclosure
    if p_pub_mapped and art_pub_mapped:
        same_pub = (p_pub_mapped == art_pub_mapped)
    else:
        same_pub = True

    # Check sponsor mention
    mentions_sponsor = False
    for sp in article_sponsors:
        sp_clean = sp.strip()
        if len(sp_clean) >= 2 and re.search(rf"\b{re.escape(sp_clean)}\b", p_caption, re.I):
            mentions_sponsor = True
            break

    # Check disclosure cue
    has_disclosure = bool(_SPONSOR_DISCLOSURE_CUES_RE.search(p_caption))

    # Check campaign title overlap (distinctive title of at least 15 chars)
    has_title_overlap = False
    if len(art_title) >= 15 and art_title.lower() in p_caption.lower():
        has_title_overlap = True

    if same_pub and (mentions_sponsor or has_disclosure or has_title_overlap):
        return True, "HUGINN_CLUSTER_VERIFIED", "Same publisher with verified sponsor/disclosure match"

    return False, "", "Unverified co-clustering without explicit link or sponsor disclosure"


def _dedup_related_content(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate related_content structs by (related_record_id, relationship_type) preserving order."""
    seen: Set[Tuple[str, str]] = set()
    result: List[Dict[str, Any]] = []
    for it in items:
        rid = str(it.get("related_record_id") or "").strip()
        rtype = str(it.get("relationship_type") or "").strip()
        key = (rid, rtype)
        if not rid or key in seen:
            continue
        seen.add(key)
        result.append(dict(it))
    return result


def run_bidirectional_content_mapping(
    *,
    clusters: List[Dict[str, Any]],
    confirmed_articles: List[Dict[str, Any]],
    existing_sponsors_map: Dict[str, Dict[str, Any]],
    current_website_rows: Optional[List[Dict[str, Any]]] = None,
    deleted_ids: Set[str],
    deleted_urls: Set[str],
    now_iso: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Map articles to companion social posts and sponsored social posts to articles bidirectionally.

    Method B: Uses Huginn's `episode.clusters` to discover cross-platform relationships:
    - Sponsored Article -> Companion Facebook, Instagram, and Telegram posts (`PROMOTED_BY_POST`).
    - Sponsored Social Post -> Mapped publisher article (`PROMOTES_ARTICLE`) and sibling posts (`SIBLING_POST`).

    Populates reciprocal `related_content` arrays directly on both sides.
    Returns (discovered_social_posts, mapped_or_updated_articles, telemetry_dict).
    """
    now_ts = now_iso or to_utc_timestamp_str(datetime.now(timezone.utc))
    telemetry: Dict[str, Any] = {
        "clusters_scanned": len(clusters),
        "article_to_social": 0,
        "social_to_article": 0,
        "total_posts_discovered": 0,
        "total_links_created": 0,
        "by_platform": {},
        "by_publisher": {},
    }

    url_to_article: Dict[str, Dict[str, Any]] = {}
    path_key_to_article: Dict[Tuple[str, str], Dict[str, Any]] = {}

    all_candidate_articles = list(confirmed_articles) + list(current_website_rows or []) + list(existing_sponsors_map.values())
    for art in all_candidate_articles:
        raw_u = str(art.get("content_url") or "").strip()
        cu = canonicalize_huginn_url(raw_u)
        if cu:
            url_to_article[cu] = art
        pk = url_path_key(raw_u)
        if pk:
            path_key_to_article[pk] = art

    deleted_canon_urls = {canonicalize_huginn_url(du) for du in deleted_urls if du}
    deleted_path_keys = {url_path_key(du) for du in deleted_urls if du}
    deleted_path_keys.discard(None)

    discovered_posts: Dict[str, Dict[str, Any]] = {}
    updated_articles: Dict[str, Dict[str, Any]] = {}

    for cluster in clusters:
        arts = cluster.get("articles") or []
        posts = cluster.get("posts") or []
        if not arts or not posts:
            continue

        matched_bim_articles: List[Dict[str, Any]] = []
        for a in arts:
            a_url = str(a.get("url") or "").strip()
            a_canon = canonicalize_huginn_url(a_url)
            a_pk = url_path_key(a_url)
            art_match = url_to_article.get(a_canon) or (path_key_to_article.get(a_pk) if a_pk else None)
            if art_match and art_match not in matched_bim_articles:
                matched_bim_articles.append(art_match)

        # Direction 1: Confirmed Article -> Companion Social Posts
        if matched_bim_articles:
            for bim_art in matched_bim_articles:
                art_id = str(bim_art.get("record_id") or "").strip()
                art_url = str(bim_art.get("content_url") or "").strip()
                art_pub = str(bim_art.get("publisher") or "").strip()
                art_title = str(bim_art.get("title") or "").strip()
                art_sponsors = list(bim_art.get("sponsors_raw") or [])

                if not art_id:
                    continue

                if art_id not in updated_articles:
                    art_copy = dict(bim_art)
                    art_copy["related_content"] = list(art_copy.get("related_content") or [])
                    updated_articles[art_id] = art_copy
                target_art = updated_articles[art_id]

                cluster_post_recs: List[Dict[str, Any]] = []

                for p in posts:
                    p_id = str(p.get("id") or p.get("post_id") or "").strip()
                    p_plat = str(p.get("platform") or p.get("social_platform") or "facebook").strip().lower()
                    if p_plat not in ("facebook", "instagram", "telegram"):
                        continue
                    if not p_id:
                        continue

                    post_rid = f"{p_plat}_{p_id}"
                    if post_rid in deleted_ids:
                        continue

                    p_raw_url = str(p.get("url") or "").strip()
                    p_canon_url = canonicalize_huginn_url(p_raw_url) or p_raw_url
                    if p_canon_url in deleted_canon_urls or p_raw_url in deleted_urls:
                        continue

                    # Validate that the co-clustered social post genuinely corresponds to the sponsored article
                    is_valid, rel_method, rel_evidence = validate_article_post_relationship(
                        post=p,
                        article=bim_art,
                        article_sponsors=art_sponsors,
                    )
                    if not is_valid:
                        continue

                    p_pub = map_huginn_publisher(p.get("publisher")) or art_pub
                    p_caption = clean_text(p.get("caption") or "", max_len=50000)
                    p_title = clean_text(p_caption[:200], max_len=200) or clean_text(art_title, max_len=200)

                    p_dt = parse_timestamp(p.get("post_time")) or parse_timestamp(bim_art.get("published_at"))
                    if p_dt is None or p_dt < INGESTION_CUTOFF_UTC:
                        continue

                    p_iso = to_utc_timestamp_str(p_dt)
                    p_images = [clean_text(u, max_len=1000) for u in (p.get("image_urls") or []) if u][:10]

                    if post_rid not in discovered_posts:
                        discovered_posts[post_rid] = {
                            "record_id": post_rid,
                            "source_platform": [p_plat],
                            "content_type": "post",
                            "publisher": p_pub,
                            "content_url": p_raw_url or p_canon_url,
                            "title": p_title,
                            "content_text": p_caption,
                            "published_at": p_iso,
                            "published_end": None,
                            "sponsors_raw": art_sponsors,
                            "media_urls": p_images,
                            "scraped_at": now_ts,
                            "meta_details": None,
                            "related_content": [],
                        }
                        telemetry["article_to_social"] += 1
                        telemetry["by_platform"][p_plat] = telemetry["by_platform"].get(p_plat, 0) + 1
                        telemetry["by_publisher"][p_pub] = telemetry["by_publisher"].get(p_pub, 0) + 1

                    post_rec = discovered_posts[post_rid]
                    cluster_post_recs.append(post_rec)

                    post_rec["related_content"].append({
                        "related_record_id": art_id,
                        "related_url": art_url,
                        "platform": "website",
                        "publisher": art_pub,
                        "relationship_type": "PROMOTES_ARTICLE",
                        "discovery_method": rel_method or "HUGINN_CLUSTER",
                        "title": art_title,
                        "discovered_at": now_ts,
                    })
                    telemetry["total_links_created"] += 1

                    target_art["related_content"].append({
                        "related_record_id": post_rid,
                        "related_url": post_rec["content_url"],
                        "platform": p_plat,
                        "publisher": p_pub,
                        "relationship_type": "PROMOTED_BY_POST",
                        "discovery_method": rel_method or "HUGINN_CLUSTER",
                        "title": p_title,
                        "discovered_at": now_ts,
                    })
                    telemetry["total_links_created"] += 1

                if len(cluster_post_recs) > 1:
                    for i, p1 in enumerate(cluster_post_recs):
                        for j, p2 in enumerate(cluster_post_recs):
                            if i != j:
                                p1["related_content"].append({
                                    "related_record_id": p2["record_id"],
                                    "related_url": p2["content_url"],
                                    "platform": p2["source_platform"][0],
                                    "publisher": p2["publisher"],
                                    "relationship_type": "SIBLING_POST",
                                    "discovery_method": "HUGINN_CLUSTER",
                                    "title": p2["title"],
                                    "discovered_at": now_ts,
                                })
                                telemetry["total_links_created"] += 1

        # Direction 2: Sponsored Social Post -> Mapped Article
        else:
            sponsored_posts_in_cluster: List[Tuple[Dict[str, Any], List[str]]] = []
            for p in posts:
                cap = str(p.get("caption") or "")
                cue_matches = _SOCIAL_EXPLICIT_DISCLOSURE_RE.findall(cap)
                if cue_matches or re.search(r"(?i)(?:#ad\b|#sp\b|paid\s+partnership\b|sponsored\s+by\b)", cap):
                    found_sponsors = [_clean_sponsor_candidate(s) for s in cue_matches if _clean_sponsor_candidate(s)]
                    sponsored_posts_in_cluster.append((p, found_sponsors))

            if sponsored_posts_in_cluster:
                for a in arts:
                    a_raw_url = clean_text(a.get("url"), max_len=1500)
                    a_canon_url = canonicalize_huginn_url(a_raw_url)
                    if not a_canon_url:
                        continue
                    if a_canon_url in deleted_canon_urls or a_raw_url in deleted_urls:
                        continue

                    a_pub = map_huginn_publisher(a.get("publisher"))
                    if not a_pub:
                        continue

                    a_dt = parse_timestamp(a.get("publication_time") or a.get("published_at"))
                    if a_dt is None or a_dt < INGESTION_CUTOFF_UTC:
                        continue

                    a_iso = to_utc_timestamp_str(a_dt)
                    a_rid = stable_website_record_id(a_pub, a_canon_url, a_iso)
                    if a_rid in deleted_ids:
                        continue

                    all_extracted_sponsors: List[str] = []
                    for _, sp_list in sponsored_posts_in_cluster:
                        for sp_name in sp_list:
                            if sp_name and sp_name not in all_extracted_sponsors:
                                all_extracted_sponsors.append(sp_name)

                    if a_rid not in updated_articles:
                        updated_articles[a_rid] = {
                            "record_id": a_rid,
                            "source_platform": ["website"],
                            "content_type": "article",
                            "publisher": a_pub,
                            "content_url": a_canon_url,
                            "title": clean_text(a.get("headline") or "", max_len=500),
                            "content_text": clean_text(a.get("body") or "", max_len=50000),
                            "published_at": a_iso,
                            "published_end": None,
                            "sponsors_raw": all_extracted_sponsors,
                            "media_urls": [],
                            "scraped_at": now_ts,
                            "meta_details": None,
                            "related_content": [],
                        }
                        telemetry["social_to_article"] += 1
                    target_art = updated_articles[a_rid]

                    cluster_post_recs2: List[Dict[str, Any]] = []

                    for p, p_sponsors in sponsored_posts_in_cluster:
                        p_id = str(p.get("id") or p.get("post_id") or "").strip()
                        p_plat = str(p.get("platform") or p.get("social_platform") or "facebook").strip().lower()
                        if p_plat not in ("facebook", "instagram", "telegram"):
                            continue
                        if not p_id:
                            continue

                        post_rid = f"{p_plat}_{p_id}"
                        if post_rid in deleted_ids:
                            continue

                        p_raw_url = str(p.get("url") or "").strip()
                        p_canon_url = canonicalize_huginn_url(p_raw_url) or p_raw_url
                        if p_canon_url in deleted_canon_urls or p_raw_url in deleted_urls:
                            continue

                        # Validate that this sponsored social post genuinely corresponds to the candidate article
                        art_candidate_dict = {
                            "content_url": a_canon_url,
                            "publisher": a_pub,
                            "title": clean_text(a.get("headline") or "", max_len=500),
                        }
                        is_valid, rel_method, rel_evidence = validate_article_post_relationship(
                            post=p,
                            article=art_candidate_dict,
                            article_sponsors=p_sponsors or all_extracted_sponsors,
                        )
                        if not is_valid:
                            continue

                        p_pub = map_huginn_publisher(p.get("publisher")) or a_pub
                        p_caption = clean_text(p.get("caption") or "", max_len=50000)
                        p_title = clean_text(p_caption[:200], max_len=200) or target_art["title"]
                        p_dt = parse_timestamp(p.get("post_time")) or a_dt
                        p_iso = to_utc_timestamp_str(p_dt) if p_dt else a_iso
                        p_images = [clean_text(u, max_len=1000) for u in (p.get("image_urls") or []) if u][:10]

                        eff_post_sponsors = p_sponsors or all_extracted_sponsors

                        if post_rid not in discovered_posts:
                            discovered_posts[post_rid] = {
                                "record_id": post_rid,
                                "source_platform": [p_plat],
                                "content_type": "post",
                                "publisher": p_pub,
                                "content_url": p_raw_url or p_canon_url,
                                "title": p_title,
                                "content_text": p_caption,
                                "published_at": p_iso,
                                "published_end": None,
                                "sponsors_raw": eff_post_sponsors,
                                "media_urls": p_images,
                                "scraped_at": now_ts,
                                "meta_details": None,
                                "related_content": [],
                            }
                            telemetry["by_platform"][p_plat] = telemetry["by_platform"].get(p_plat, 0) + 1
                            telemetry["by_publisher"][p_pub] = telemetry["by_publisher"].get(p_pub, 0) + 1

                        post_rec = discovered_posts[post_rid]
                        cluster_post_recs2.append(post_rec)

                        post_rec["related_content"].append({
                            "related_record_id": a_rid,
                            "related_url": a_canon_url,
                            "platform": "website",
                            "publisher": a_pub,
                            "relationship_type": "PROMOTES_ARTICLE",
                            "discovery_method": rel_method or "HUGINN_CLUSTER",
                            "title": target_art["title"],
                            "discovered_at": now_ts,
                        })
                        telemetry["total_links_created"] += 1

                        target_art["related_content"].append({
                            "related_record_id": post_rid,
                            "related_url": post_rec["content_url"],
                            "platform": p_plat,
                            "publisher": p_pub,
                            "relationship_type": "PROMOTED_BY_POST",
                            "discovery_method": rel_method or "HUGINN_CLUSTER",
                            "title": p_title,
                            "discovered_at": now_ts,
                        })
                        telemetry["total_links_created"] += 1

                    if len(cluster_post_recs2) > 1:
                        for i, p1 in enumerate(cluster_post_recs2):
                            for j, p2 in enumerate(cluster_post_recs2):
                                if i != j:
                                    p1["related_content"].append({
                                        "related_record_id": p2["record_id"],
                                        "related_url": p2["content_url"],
                                        "platform": p2["source_platform"][0],
                                        "publisher": p2["publisher"],
                                        "relationship_type": "SIBLING_POST",
                                        "discovery_method": "HUGINN_CLUSTER",
                                        "title": p2["title"],
                                        "discovered_at": now_ts,
                                    })
                                    telemetry["total_links_created"] += 1

    for post in discovered_posts.values():
        post["related_content"] = _dedup_related_content(post.get("related_content") or [])

    for art in updated_articles.values():
        art["related_content"] = _dedup_related_content(art.get("related_content") or [])

    telemetry["total_posts_discovered"] = len(discovered_posts)

    return list(discovered_posts.values()), list(updated_articles.values()), telemetry


def run_huginn_discovery(
    *,
    bq_client: Any,
    window_start_utc: datetime,
    window_end_utc: datetime,
    existing_sponsors_map: Dict[str, Dict[str, Any]],
    current_website_rows: List[Dict[str, Any]],
    deleted_ids: Set[str],
    deleted_urls: Set[str],
    project_id: str = DEFAULT_PROJECT_ID,
    huginn_dataset: str = DEFAULT_HUGINN_DATASET,
    huginn_table: str = DEFAULT_HUGINN_TABLE,
    posts_table: str = DEFAULT_HUGINN_POSTS_TABLE,
    clusters_dataset: str = DEFAULT_HUGINN_CLUSTERS_DATASET,
    clusters_table: str = DEFAULT_HUGINN_CLUSTERS_TABLE,
    lookback_days: int = DEFAULT_HUGINN_LOOKBACK_DAYS,
    max_tier2_fetches: int = DEFAULT_MAX_TIER2_FETCHES,
    max_tier3_calls: int = DEFAULT_MAX_TIER3_CALLS,
    enable_tier2: bool = True,
    enable_tier3: bool = True,
    enable_social_connector: bool = True,
    enable_bidirectional_mapping: bool = True,
    fetch_fn: Optional[Callable[[], Tuple[List[Dict[str, Any]], Dict[str, Any]]]] = None,
    social_fetch_fn: Optional[Callable[[], Tuple[List[Dict[str, Any]], Dict[str, Any]]]] = None,
    clusters_fetch_fn: Optional[Callable[[], Tuple[List[Dict[str, Any]], Dict[str, Any]]]] = None,
    tier2_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    tier3_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    out_social_hints: Optional[Dict[str, List[str]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Discover missed sponsored articles from Huginn BigQuery safely and idempotently.

    Combines Huginn's `mastertable_articles` (with `articles_table` raw_html join) and
    Huginn's existing post-to-article URL connector in `mastertable_posts` (read-only) to
    recover missed publisher articles and missing companion sponsor attributions.

    Returns (confirmed_sponsor_rows, telemetry_dict). Never raises on Huginn unavailability:
    instead returns ([], telemetry_with_degraded_status).
    """
    lookback_start = max(window_start_utc - timedelta(days=max(0, lookback_days)), INGESTION_CUTOFF_UTC)
    now_utc = datetime.now(timezone.utc)
    # Include slight overlap up to min(window_end + 12h, now_utc) for late-arriving discovery
    lookback_end = min(window_end_utc + timedelta(hours=12), now_utc + timedelta(minutes=5))
    if lookback_end <= lookback_start:
        lookback_end = window_end_utc

    stats: Dict[str, Any] = {
        "enabled": True,
        "status": "SUCCESS",
        "source_table": f"{project_id}.{huginn_dataset}.{huginn_table}",
        "social_posts_table": f"{project_id}.{huginn_dataset}.{posts_table}",
        "lookback_start_utc": to_utc_timestamp_str(lookback_start),
        "lookback_end_utc": to_utc_timestamp_str(lookback_end),
        "lookback_days": int(lookback_days),
        "huginn_rows_scanned": 0,
        "monitored_publisher_rows": 0,
        "skipped_unmonitored_publisher": 0,
        "skipped_invalid_or_pre2026_date": 0,
        "already_in_bim": 0,
        "deleted_or_rejected": 0,
        "uncertain_duplicates": 0,
        "absent_from_bim": 0,
        "screened_candidates": 0,
        "tier1_confirmed": 0,
        "tier2_checked": 0,
        "tier2_confirmed": 0,
        "tier3_checked": 0,
        "tier3_confirmed": 0,
        "confirmed_sponsored": 0,
        "rejected_non_sponsored": 0,
        "uncertain_skipped": 0,
        "social_posts_scanned": 0,
        "social_links_matched": 0,
        "social_sponsored_links": 0,
        "social_discovered_candidates": 0,
        "social_discovered_confirmed": 0,
        "social_attributed_records": 0,
        "method_a_candidates": 0,
        "method_a_confirmed": 0,
        "method_b_clusters_scanned": 0,
        "method_b_article_to_social": 0,
        "method_b_social_to_article": 0,
        "method_b_total_posts_discovered": 0,
        "method_b_related_links_created": 0,
        "method_b_by_platform": {},
        "method_b_by_publisher": {},
        "bq_bytes_processed": 0,
        "bq_bytes_billed": 0,
        "bq_query_count": 0,
        "by_publisher": {},
        "sample_confirmed_urls": [],
        "error": None,
    }

    try:
        if fetch_fn is not None:
            raw_rows, fetch_meta = fetch_fn()
        elif bq_client is None:
            stats["enabled"] = False
            stats["status"] = "SKIPPED"
            return [], stats
        else:
            raw_rows, fetch_meta = fetch_huginn_candidates_from_bq(
                bq_client,
                project_id=project_id,
                huginn_dataset=huginn_dataset,
                huginn_table=huginn_table,
                window_start_utc=lookback_start,
                window_end_utc=lookback_end,
            )
        if isinstance(fetch_meta, dict):
            stats["bq_bytes_processed"] += int(fetch_meta.get("bytes_processed") or 0)
            stats["bq_bytes_billed"] += int(fetch_meta.get("bytes_billed") or 0)
            stats["bq_query_count"] += int(fetch_meta.get("query_count") or 0)
    except Exception as exc:
        err_str = str(exc)[:300]
        stats["status"] = "DEGRADED"
        stats["error"] = err_str
        print(f"Warning: Huginn supplementary discovery unavailable ({err_str}); continuing primary ingestion cleanly.")
        return [], stats

    stats["huginn_rows_scanned"] = len(raw_rows)

    # Read-only reuse of Huginn's post-to-article URL connector (`mastertable_posts`)
    social_link_index: Dict[str, Dict[str, Any]] = {}
    social_url_sponsor_hints: Dict[str, Dict[str, Any]] = {}
    if enable_social_connector:
        try:
            if social_fetch_fn is not None:
                social_rows, social_meta = social_fetch_fn()
            elif bq_client is not None:
                social_rows, social_meta = fetch_huginn_social_url_links_from_bq(
                    bq_client,
                    project_id=project_id,
                    huginn_dataset=huginn_dataset,
                    posts_table=posts_table,
                    window_start_utc=lookback_start,
                    window_end_utc=lookback_end,
                )
            else:
                social_rows, social_meta = [], {}

            if isinstance(social_meta, dict):
                stats["bq_bytes_processed"] += int(social_meta.get("bytes_processed") or 0)
                stats["bq_bytes_billed"] += int(social_meta.get("bytes_billed") or 0)
                stats["bq_query_count"] += int(social_meta.get("query_count") or 0)

            stats["social_posts_scanned"] = len(social_rows)
            extracted_social = extract_social_post_publisher_links(social_rows)
            social_link_index = extracted_social["social_link_index"]
            social_url_sponsor_hints = extracted_social["social_url_sponsor_hints"]
            stats["social_links_matched"] = len(social_link_index)
            stats["social_sponsored_links"] = len(social_url_sponsor_hints)
            if out_social_hints is not None:
                for cu_hint, hint_obj in social_url_sponsor_hints.items():
                    if hint_obj.get("sponsors"):
                        out_social_hints[cu_hint] = list(hint_obj["sponsors"])
        except Exception as exc:
            # Never fail discovery if mastertable_posts is temporarily unavailable
            stats["social_connector_error"] = str(exc)[:200]

    # Merge post-only sponsored URL candidates absent from raw_rows into screening queue
    raw_canon_urls = {
        canonicalize_huginn_url(clean_text(r.get("url"), max_len=1500))
        for r in raw_rows
        if r.get("url")
    }
    augmented_rows = list(raw_rows)
    for cu_hint, hint_obj in social_url_sponsor_hints.items():
        if cu_hint in raw_canon_urls:
            continue
        augmented_rows.append(
            {
                "url": cu_hint,
                "publisher": hint_obj.get("publisher"),
                "headline": hint_obj.get("headline") or "",
                "byline": "",
                "published_at": hint_obj.get("published_at"),
                "body_text": hint_obj.get("sample_evidence") or "",
                "text_signal": True,
                "html_signal": False,
                "html_tags": [],
                "_from_social_connector": True,
            }
        )
        stats["social_discovered_candidates"] += 1
    raw_rows = augmented_rows

    # Build authoritative deduplication indexes from existing BigQuery sponsors + current run website_sponsors
    known_record_ids: Set[str] = set()
    known_canon_urls: Set[str] = set()
    known_path_keys: Set[Tuple[str, str]] = set()
    known_headline_dates: Set[Tuple[str, str, str]] = set()

    for rec in list(existing_sponsors_map.values()) + list(current_website_rows):
        rid = str(rec.get("record_id") or "").strip()
        if rid:
            known_record_ids.add(rid)
        u = str(rec.get("content_url") or "").strip()
        cu = canonicalize_huginn_url(u)
        if cu:
            known_canon_urls.add(cu)
        pk = url_path_key(u)
        if pk:
            known_path_keys.add(pk)
        pub = str(rec.get("publisher") or "").strip()
        hkey = normalize_headline_key(rec.get("title"))
        pub_dt = parse_timestamp(rec.get("published_at"))
        if pub and hkey and pub_dt is not None:
            d_sgt = pub_dt.astimezone(SGT_TZ).date()
            for delta in (-1, 0, 1):
                known_headline_dates.add((pub, hkey, (d_sgt + timedelta(days=delta)).isoformat()))

    deleted_canon_urls: Set[str] = set()
    deleted_path_keys: Set[Tuple[str, str]] = set()
    for du in deleted_urls:
        dcu = canonicalize_huginn_url(du)
        if dcu:
            deleted_canon_urls.add(dcu)
        dpk = url_path_key(du)
        if dpk:
            deleted_path_keys.add(dpk)

    seen_new_record_ids: Set[str] = set()
    seen_new_canon_urls: Set[str] = set()
    confirmed_rows: List[Dict[str, Any]] = []
    scraped_at_iso = to_utc_timestamp_str(datetime.now(timezone.utc))

    tier2_used = 0
    tier3_used = 0

    for row in raw_rows:
        canon_pub = map_huginn_publisher(row.get("publisher"))
        if not canon_pub:
            stats["skipped_unmonitored_publisher"] += 1
            continue

        stats["monitored_publisher_rows"] += 1
        pub_bucket = stats["by_publisher"].setdefault(
            canon_pub,
            {
                "scanned": 0,
                "already_in_bim": 0,
                "absent": 0,
                "deleted_or_rejected": 0,
                "uncertain_duplicates": 0,
                "candidates": 0,
                "confirmed": 0,
            },
        )
        pub_bucket["scanned"] += 1

        raw_url = clean_text(row.get("url"), max_len=1500)
        canon_url = canonicalize_huginn_url(raw_url)
        if not canon_url:
            stats["skipped_invalid_or_pre2026_date"] += 1
            continue

        pk = url_path_key(raw_url)
        headline_val = clean_text(row.get("headline") or row.get("title"), max_len=500)
        hkey = normalize_headline_key(headline_val)
        pub_dt = parse_timestamp(row.get("published_at"))
        pub_iso = to_utc_timestamp_str(pub_dt) if pub_dt is not None else None
        new_rid = stable_website_record_id(canon_pub, canon_url, pub_iso)
        legacy_rid = stable_website_record_id(canon_pub, raw_url, pub_iso)

        # Check deleted/rejected FIRST so rejected records are never reintroduced
        if (
            new_rid in deleted_ids
            or legacy_rid in deleted_ids
            or canon_url in deleted_canon_urls
            or raw_url in deleted_urls
            or (pk is not None and pk in deleted_path_keys)
        ):
            stats["deleted_or_rejected"] += 1
            pub_bucket["deleted_or_rejected"] += 1
            continue

        # Enforce 2026-onward retention cutoff early so pre-2026 rows never enter screening or Tier 2/3
        if pub_dt is not None and pub_dt < INGESTION_CUTOFF_UTC:
            stats["skipped_invalid_or_pre2026_date"] += 1
            continue

        # Check exact / canonical / redirect-headline duplicate against BIM
        is_known = (
            new_rid in known_record_ids
            or legacy_rid in known_record_ids
            or canon_url in known_canon_urls
            or new_rid in seen_new_record_ids
            or canon_url in seen_new_canon_urls
        )
        if not is_known and pub_dt is not None and hkey:
            d_sgt_str = pub_dt.astimezone(SGT_TZ).date().isoformat()
            if (canon_pub, hkey, d_sgt_str) in known_headline_dates:
                is_known = True

        if is_known:
            stats["already_in_bim"] += 1
            pub_bucket["already_in_bim"] += 1
            continue

        # Path match with differing non-tracking query params -> uncertain duplicate status
        if pk is not None and pk in known_path_keys:
            stats["uncertain_duplicates"] += 1
            pub_bucket["uncertain_duplicates"] += 1
            continue

        stats["absent_from_bim"] += 1
        pub_bucket["absent"] += 1

        # Reconstruct bounded screening text from body_head + body_tail (or full body_text in tests)
        body_full = str(row.get("body_text") or "")
        if not body_full:
            bh = str(row.get("body_head") or "")
            bt = str(row.get("body_tail") or "")
            body_full = f"{bh}\n{bt}".strip() if bt and bt not in bh else bh
        html_tags = " ".join(str(x) for x in (row.get("html_tags") or []) if x)
        raw_html_effective = str(row.get("raw_html") or html_tags or "")

        row_eval = {
            "url": canon_url,
            "raw_url": raw_url,
            "canonical_publisher": canon_pub,
            "headline": headline_val,
            "byline": clean_text(row.get("byline"), max_len=250),
            "body_text": body_full,
            "raw_html": raw_html_effective,
        }

        from_social = bool(row.get("_from_social_connector"))
        has_pre_signal = bool(row.get("text_signal")) or bool(row.get("html_signal")) or bool(_URL_SPONSORED_PATH_RE.search(canon_url))
        if from_social:
            # Post-only URL candidates always require article-level verification (Tier 2/3) before acceptance
            t1_ok, t1_reason, t1_sponsors = False, "", []
        else:
            t1_ok, t1_reason, t1_sponsors = evaluate_tier1_disclosure(row_eval)

        if not t1_ok and not has_pre_signal and not from_social:
            # No disclosure signal -> regular news article
            continue

        stats["screened_candidates"] += 1
        pub_bucket["candidates"] += 1

        verified_sponsored = False
        final_sponsors: List[str] = []
        evidence_source = ""
        confirmed_tier_key = ""
        eff_url = canon_url
        eff_pub_dt = pub_dt
        t2_res: Dict[str, Any] = {}

        if t1_ok:
            verified_sponsored = True
            final_sponsors = t1_sponsors
            evidence_source = f"tier1:{t1_reason}"
            confirmed_tier_key = "tier1_confirmed"
        else:
            # Borderline candidate or social-post-discovered candidate: escalate to Tier 2 HTML / Tier 3 Gemini
            weak_text = "\n".join([raw_url, row_eval["headline"], row_eval["byline"], body_full])
            if not from_social and not _WEAK_SPONSOR_HINT_RE.search(weak_text):
                stats["rejected_non_sponsored"] += 1
                continue

            if enable_tier2 and tier2_used < max_tier2_fetches:
                tier2_used += 1
                stats["tier2_checked"] += 1
                t2_res = tier2_fn(row_eval) if tier2_fn is not None else tier2_verify_candidate(row_eval)

                if not eff_pub_dt and t2_res.get("published_at"):
                    eff_pub_dt = t2_res["published_at"]
                t2_iso = to_utc_timestamp_str(eff_pub_dt) if eff_pub_dt is not None else pub_iso

                # Handle HTTP redirect canonicalization back into duplicate/deleted checks
                t2_canon = canonicalize_huginn_url(t2_res.get("canonical_url") or t2_res.get("final_url") or "")
                if t2_canon:
                    t2_rid = stable_website_record_id(canon_pub, t2_canon, t2_iso)
                    if t2_rid in deleted_ids or t2_canon in deleted_canon_urls:
                        stats["deleted_or_rejected"] += 1
                        pub_bucket["deleted_or_rejected"] += 1
                        continue
                    if t2_rid in known_record_ids or t2_canon in known_canon_urls or t2_rid in seen_new_record_ids:
                        stats["already_in_bim"] += 1
                        pub_bucket["already_in_bim"] += 1
                        continue
                    eff_url = t2_canon

                if t2_res.get("explicit_disclosure"):
                    verified_sponsored = True
                    final_sponsors = t2_res.get("sponsors") or []
                    evidence_source = f"tier2:{t2_res.get('disclosure_reason') or 'http_disclosure'}"
                    if from_social:
                        evidence_source = f"social+{evidence_source}"
                    confirmed_tier_key = "tier2_confirmed"

            if not verified_sponsored and enable_tier3 and tier3_used < max_tier3_calls:
                tier3_used += 1
                stats["tier3_checked"] += 1
                t3_input = dict(row_eval)
                if t2_res.get("text_snippet"):
                    t3_input["body_text"] = t2_res["text_snippet"]
                t3_res = (
                    tier3_fn(t3_input)
                    if tier3_fn is not None
                    else _vertex_gemini_verify_uncertain(t3_input, project_id=project_id)
                )
                decision = str(t3_res.get("decision") or "UNCERTAIN").upper()
                if decision == "CONFIRMED_SPONSORED":
                    verified_sponsored = True
                    final_sponsors = list(t3_res.get("sponsor_names") or [])
                    evidence_source = "tier3:gemini_grounded"
                    if from_social:
                        evidence_source = f"social+{evidence_source}"
                    confirmed_tier_key = "tier3_confirmed"
                elif decision == "NOT_SPONSORED":
                    stats["rejected_non_sponsored"] += 1
                    continue
                else:
                    stats["uncertain_skipped"] += 1
                    continue

            if not verified_sponsored:
                stats["rejected_non_sponsored"] += 1
                continue

        # Backfill missing sponsors cleanly from Huginn's companion social post disclosure when empty
        if not final_sponsors:
            hint_match = social_url_sponsor_hints.get(eff_url) or social_url_sponsor_hints.get(canon_url)
            if hint_match and hint_match.get("sponsors"):
                final_sponsors = list(hint_match["sponsors"])
                stats["social_attributed_records"] += 1
                evidence_source = f"{evidence_source}+social_attr" if evidence_source else "social_attr"

        # Validate published_at and enforce strict >= 2026-01-01 SGT boundary AFTER possible Tier 2 extraction
        if eff_pub_dt is None or eff_pub_dt < INGESTION_CUTOFF_UTC:
            stats["skipped_invalid_or_pre2026_date"] += 1
            continue

        eff_iso = to_utc_timestamp_str(eff_pub_dt)
        eff_rid = stable_website_record_id(canon_pub, eff_url, eff_iso)
        if eff_rid in known_record_ids or eff_rid in seen_new_record_ids or eff_rid in deleted_ids:
            stats["already_in_bim"] += 1
            continue

        seen_new_record_ids.add(eff_rid)
        seen_new_canon_urls.add(canon_url)
        seen_new_canon_urls.add(eff_url)
        if hkey:
            known_headline_dates.add((canon_pub, hkey, eff_pub_dt.astimezone(SGT_TZ).date().isoformat()))

        if confirmed_tier_key:
            stats[confirmed_tier_key] += 1
        if from_social:
            stats["social_discovered_confirmed"] += 1
        stats["confirmed_sponsored"] += 1
        pub_bucket["confirmed"] += 1
        if len(stats["sample_confirmed_urls"]) < 15:
            stats["sample_confirmed_urls"].append(
                {
                    "publisher": canon_pub,
                    "url": eff_url,
                    "record_id": eff_rid,
                    "tier": evidence_source,
                    "sponsors_raw": final_sponsors,
                }
            )

        rich_body = body_full if len(body_full) >= len(str(t2_res.get("text_snippet") or "")) else str(t2_res.get("text_snippet") or "")
        confirmed_rows.append(
            {
                "record_id": eff_rid,
                "source_platform": ["website"],
                "content_type": "article",
                "publisher": canon_pub,
                "content_url": eff_url,
                "title": headline_val,
                "content_text": clean_text(rich_body, max_len=50000),
                "published_at": to_utc_timestamp_str(eff_pub_dt),
                "published_end": None,
                "sponsors_raw": final_sponsors,
                "media_urls": [clean_text(row.get("lead_image_url"), max_len=1000)] if row.get("lead_image_url") else [],
                "scraped_at": scraped_at_iso,
                "meta_details": None,
                "related_content": [],
            }
        )

    stats["method_a_candidates"] = stats["screened_candidates"]
    stats["method_a_confirmed"] = stats["confirmed_sponsored"]

    # Method B: Bidirectional Content Mapping Discovery (episode.clusters)
    if enable_bidirectional_mapping and (bq_client is not None or clusters_fetch_fn is not None):
        try:
            if clusters_fetch_fn is not None:
                cluster_rows, cluster_meta = clusters_fetch_fn()
            else:
                cluster_rows, cluster_meta = fetch_huginn_clusters_from_bq(
                    bq_client,
                    project_id=project_id,
                    clusters_dataset=clusters_dataset,
                    clusters_table=clusters_table,
                )
            if isinstance(cluster_meta, dict):
                stats["bq_bytes_processed"] += int(cluster_meta.get("bytes_processed") or 0)
                stats["bq_bytes_billed"] += int(cluster_meta.get("bytes_billed") or 0)
                stats["bq_query_count"] += int(cluster_meta.get("query_count") or 0)

            stats["method_b_clusters_scanned"] = len(cluster_rows)

            discovered_social_posts, mapped_articles, mapping_telemetry = run_bidirectional_content_mapping(
                clusters=cluster_rows,
                confirmed_articles=confirmed_rows,
                existing_sponsors_map=existing_sponsors_map,
                current_website_rows=current_website_rows,
                deleted_ids=deleted_ids,
                deleted_urls=deleted_urls,
                now_iso=scraped_at_iso,
            )

            stats["method_b_article_to_social"] = mapping_telemetry.get("article_to_social", 0)
            stats["method_b_social_to_article"] = mapping_telemetry.get("social_to_article", 0)
            stats["method_b_total_posts_discovered"] = len(discovered_social_posts)
            stats["method_b_related_links_created"] = mapping_telemetry.get("total_links_created", 0)
            stats["method_b_by_platform"] = mapping_telemetry.get("by_platform", {})
            stats["method_b_by_publisher"] = mapping_telemetry.get("by_publisher", {})

            # Combine confirmed Method A articles, recovered Method B articles, and discovered social posts
            combined_all: Dict[str, Dict[str, Any]] = {}
            for r in confirmed_rows:
                combined_all[r["record_id"]] = r
            for r in mapped_articles:
                combined_all[r["record_id"]] = r
            for r in discovered_social_posts:
                combined_all[r["record_id"]] = r

            confirmed_rows = list(combined_all.values())

        except Exception as exc:
            stats["method_b_error"] = str(exc)[:250]
            print(f"Notice: Method B bidirectional mapping encountered non-fatal error: {exc}")

    return confirmed_rows, stats
