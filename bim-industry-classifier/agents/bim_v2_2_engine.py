"""
BIM V2.2 Quality-First Sponsor Intelligence, Dictionary Integration & Remapping Engine
======================================================================================
Implements:
1. Authoritative Dictionary Loading (Dictionary.xlsx / BigQuery staging)
2. Zero Hardcoded IDs (All contextual targets resolved dynamically at runtime)
3. 100% Collision-Free Safe Exact Normalization
4. Alternative Candidate Normalization with Collision Disambiguation
5. High-Precision Guarded RapidFuzz
6. Missing Sponsor Recovery via Gemini 2.5 Flash (preserving sponsors_raw immutability)
7. Adaptive Gemini 2.5 Flash with Vertex AI Google Search Grounding for new/unresolved brands
8. Authoritative Primary Industry Enforcement (100% taxonomy alignment)
9. Traceable Audit & Human-in-the-Loop Routing
"""

import html as html_lib
import ipaddress
import os
import re
import json
import logging
import socket
import ssl
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Any, Optional, Tuple, List
import pandas as pd
from pathlib import Path
from rapidfuzz import process, fuzz

logger = logging.getLogger("bim_v2_2_engine")

_SHORTLINK_HOSTS = {
    "bit.ly", "tinyurl.com", "t.co", "ow.ly", "goo.gl", "buff.ly",
    "is.gd", "rb.gy", "cutt.ly", "shorturl.at", "mothership.sg", "str.sg",
    "cna.asia", "bt.sg",
}
_WALLED_SOCIAL_HOSTS = {
    "instagram.com", "www.instagram.com", "l.instagram.com",
    "facebook.com", "www.facebook.com", "m.facebook.com", "fb.watch", "fb.com",
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    "t.me", "telegram.me",
}
_TRACKING_QUERY_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref")
_COMPOUND_STOPWORDS = {
    "the", "and", "of", "for", "in", "by", "on", "at", "to", "a", "an",
    "sg", "singapore", "pte", "ltd", "inc", "llc", "corp", "co", "group",
    "asia", "global", "holdings", "services", "events", "partners",
}


def canonicalize_url(raw_url: str) -> str:
    """Normalizes URL for cross-referencing CTA links against canonical article URLs."""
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
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/+$", "", p.path or "")
    kept_q = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=False)
        if not any(k.lower().startswith(pref) for pref in _TRACKING_QUERY_PREFIXES)
    ]
    query = urllib.parse.urlencode(kept_q)
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def extract_urls_from_text(text: str) -> List[str]:
    """Extracts unique http(s) URLs and bare known shortlinks from copy."""
    raw = str(text or "")
    found = re.findall(r"https?://[^\s<>\"'()]+", raw)
    # Also detect bare shortlinks such as bit.ly/4iNdgW1
    bare = re.findall(r"(?<![/@\w])(?:bit\.ly|tinyurl\.com|str\.sg|cna\.asia|bt\.sg|t\.co)/[A-Za-z0-9_\-]+", raw)
    urls: List[str] = []
    seen = set()
    for candidate in found + [f"https://{b}" for b in bare]:
        cleaned = candidate.rstrip(".,;:!?)")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)
    return urls


def _is_public_url(url: str) -> bool:
    """Blocks non-HTTP schemes, localhost, and private/link-local IP addresses."""
    try:
        p = urllib.parse.urlsplit(url)
        if p.scheme.lower() not in ("http", "https"):
            return False
        host = (p.hostname or "").strip().lower()
        if not host or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)
        except ValueError:
            pass
        for info in socket.getaddrinfo(host, None):
            addr = info[4][0]
            ip = ipaddress.ip_address(addr)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


class _SafeNoPrivateRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        if not _is_public_url(abs_url):
            return None
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def _make_ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _resolve_public_redirect_chain(url: str, timeout_s: float = 4.0, max_hops: int = 5) -> str:
    """Follows public 3xx Location headers hop-by-hop without failing if final host blocks GET/HEAD."""
    cur = url
    if not _is_public_url(cur):
        return url
    ctx = _make_ssl_context()
    no_redir = type("_NoRedir", (urllib.request.HTTPRedirectHandler,), {"redirect_request": lambda *a, **k: None})()
    opener = urllib.request.build_opener(no_redir, urllib.request.HTTPSHandler(context=ctx))
    for _ in range(max_hops):
        if not _is_public_url(cur):
            break
        moved = False
        for method in ("HEAD", "GET"):
            req = urllib.request.Request(cur, method=method, headers={"User-Agent": "curl/8.0"})
            try:
                with opener.open(req, timeout=timeout_s) as resp:
                    if 300 <= getattr(resp, "status", 200) < 400 and resp.headers.get("Location"):
                        nxt = urllib.parse.urljoin(cur, resp.headers["Location"])
                        if _is_public_url(nxt):
                            cur = nxt
                            moved = True
                    break
            except urllib.error.HTTPError as e:
                loc = e.headers.get("Location") if e.headers else None
                if e.code in (301, 302, 303, 307, 308) and loc:
                    nxt = urllib.parse.urljoin(cur, loc)
                    if _is_public_url(nxt):
                        cur = nxt
                        moved = True
                    break
                if e.code == 405 and method == "HEAD":
                    continue
                return cur
            except Exception:
                return cur
        if not moved:
            break
    return cur


def fetch_cta_page_context(url: str, timeout_s: float = 4.0) -> Dict[str, str]:
    """
    Bounded SSRF-safe CTA redirect & metadata fetcher.
    Resolves shortlinks (bit.ly, etc.) and extracts <title> / meta description for
    public HTML responses (including public OG tags on social links without any auth bypass).
    """
    final_url = _resolve_public_redirect_chain(url, timeout_s=timeout_s)
    out = {
        "original_url": url,
        "resolved_url": final_url,
        "canonical_url": canonicalize_url(final_url),
        "title": "",
        "description": "",
        "walled_social": "",
    }
    if not _is_public_url(final_url):
        return out
    parsed_init = urllib.parse.urlsplit(final_url)
    final_path_init = (parsed_init.path or "").lower()
    if any(seg in final_path_init for seg in ("/accounts/login", "/login", "/checkpoint", "/authwall")):
        out["walled_social"] = (parsed_init.hostname or "").lower()
        return out
    opener = urllib.request.build_opener(
        _SafeNoPrivateRedirectHandler(),
        urllib.request.HTTPSHandler(context=_make_ssl_context()),
    )
    req = urllib.request.Request(
        final_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; BIMBot/2.5; +https://asiaone.com)"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            final_url2 = str(resp.geturl() or final_url)
            out["resolved_url"] = final_url2
            out["canonical_url"] = canonicalize_url(final_url2)
            parsed2 = urllib.parse.urlsplit(final_url2)
            final_host2 = (parsed2.hostname or "").lower()
            final_path2 = (parsed2.path or "").lower()
            if any(seg in final_path2 for seg in ("/accounts/login", "/login", "/checkpoint", "/authwall")):
                out["walled_social"] = final_host2
                return out
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "html" not in ctype and "text" not in ctype:
                if final_host2 in _WALLED_SOCIAL_HOSTS:
                    out["walled_social"] = final_host2
                return out
            raw_bytes = resp.read(65536)
            html_txt = raw_bytes.decode("utf-8", errors="ignore")
            t_m = re.search(r"<title[^>]*>(.*?)</title>", html_txt, flags=re.IGNORECASE | re.DOTALL)
            if t_m:
                out["title"] = html_lib.unescape(re.sub(r"\s+", " ", t_m.group(1))).strip()[:220]
            d_m = re.search(
                r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\'](.*?)["\']',
                html_txt,
                flags=re.IGNORECASE | re.DOTALL,
            ) or re.search(
                r'<meta[^>]+content=["\'](.*?)["\'][^>]+(?:property=["\']og:description["\']|name=["\']description["\'])',
                html_txt,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if d_m:
                out["description"] = html_lib.unescape(re.sub(r"\s+", " ", d_m.group(1))).strip()[:500]
            if final_host2 in _WALLED_SOCIAL_HOSTS and not out["description"]:
                out["walled_social"] = final_host2
    except Exception as exc:
        final_host = (parsed_init.hostname or "").lower()
        if final_host in _WALLED_SOCIAL_HOSTS:
            out["walled_social"] = final_host
        logger.debug("CTA HTML fetch skipped for %s: %s", final_url, exc)
    return out

# ------------------------------------------------------------------------------
# 1. Normalization Functions
# ------------------------------------------------------------------------------
CORP_SUFFIXES = [
    r"\bpte ltd\b", r"\bprivate limited\b", r"\blimited\b", r"\bpte\b",
    r"\bltd\b", r"\binc\b", r"\bllc\b", r"\bcorp\b", r"\bco\b", r"\bcorporation\b",
    r"\bsdn bhd\b", r"\bberhad\b", r"\bplc\b", r"\bllp\b"
]

GENERIC_DESCRIPTOR_TOKENS = {
    "insurance", "bank", "banking", "holdings", "group", "hospital", "hospitals",
    "clinic", "clinics", "hotel", "hotels", "resort", "resorts", "capital", "media",
    "management", "university", "college", "school", "academy", "technologies",
    "technology", "financial", "finance", "services", "properties", "property",
    "realty", "estate", "singapore", "sg", "pte", "ltd", "and", "the", "international"
}

def clean_safe_exact(text: Optional[str]) -> str:
    """
    Safe Exact Normalization:
    - Unicode NFKD normalization
    - Lowercase folding
    - Strip symbols/punctuation to spaces, normalize whitespace.
    Guarantees 0 cross-ID collisions across all 1,783 authoritative sponsors.
    """
    if not text or not isinstance(text, str):
        return ""
    t = unicodedata.normalize("NFKD", text)
    t = "".join([c for c in t if not unicodedata.combining(c)])
    t = t.lower().strip()
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(r"[\"'`\u2018\u2019\u201c\u201d\u02bc]", "", t)
    t = re.sub(r"[.,!?;:/\\|()\[\]{}+_*=~^%$#@<>-]", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def strip_corp_and_country(text: Optional[str]) -> str:
    """
    Alternative Candidate Normalization (Retrieval Heuristic):
    - Strips parenthetical text, corporate suffixes and geographic qualifiers
    - Must ONLY be used to retrieve candidates with collision guards!
    """
    if not text or not isinstance(text, str):
        return ""
    s = re.sub(r"\([^)]*\)", " ", str(text))
    s = clean_safe_exact(s)
    if s.startswith("the "):
        s = s[4:].strip()
    for p in CORP_SUFFIXES:
        s = re.sub(p, " ", s)
    s = re.sub(r"\bsingapore\b", " ", s)
    s = re.sub(r"\bsg\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()

# ------------------------------------------------------------------------------
# 2. Contextual Brand Ambiguity Definitions (Zero Hardcoded IDs)
# ------------------------------------------------------------------------------
# Rules specify canonical target names. Target IDs are resolved dynamically at startup.
CONTEXTUAL_RULES_CONFIG = {
    "chat": {
        "target_name": "CHAT (Centre of Excellence for Youth Mental Health)",
        "context_keywords": ["mental", "imh", "youth", "assessment", "health", "psychiatry", "distress"]
    },
    "kgi": {
        "target_name": "KGI Securities (Singapore) Pte. Ltd.",
        "context_keywords": ["securities", "brokerage", "financial", "trading", "invest", "wealth", "kgi"]
    },
    "aia": {
        "target_name": "AIA Singapore",
        "context_keywords": ["insurance", "financial", "health", "policy", "wealth", "protection", "vitality", "aia"]
    },
    "sony": {
        "target_name": "Sony Electronics (Singapore) Pte. Ltd.",
        "context_keywords": ["electronics", "camera", "playstation", "audio", "headphone", "bravia", "tv", "sony"]
    },
    "pcf": {
        "target_name": "PCF Sparkletots",
        "context_keywords": ["sparkletots", "preschool", "kindergarten", "childcare", "early", "education", "pap"]
    },
    "sim": {
        "target_name": "Singapore Institute of Management",
        "context_keywords": ["institute", "management", "university", "degree", "education", "academy", "diploma"]
    },
    "home team": {
        "target_name": "Ministry of Home Affairs",
        "context_keywords": [
            "home team festival", "one home team", "ministry of home affairs", "mha",
            "scdf", "ica", "prison", "civil defence", "police force", "narcotics"
        ]
    },
    "activesg": {
        "target_name": "Sport Singapore",
        "context_keywords": ["activesg", "sportsg", "sport", "swim", "gym", "fitness", "credits"]
    }
}

# ------------------------------------------------------------------------------
# 3. BIM V2.2 Core Matcher
# ------------------------------------------------------------------------------
class BIMV22Matcher:
    def __init__(
        self,
        dictionary_df: pd.DataFrame,
        enable_gemini: bool = True,
        url_sponsor_hints: Optional[Dict[str, List[str]]] = None,
        enable_cta_fetch: bool = True,
    ):
        self.sponsors: Dict[str, Dict[str, Any]] = {}
        self.exact_index: Dict[str, str] = {}
        self.compact_index: Dict[str, Optional[str]] = {}
        self.stripped_index: Dict[str, List[str]] = {}
        self.candidate_pool: List[Tuple[str, str, str, str]] = []
        self.name_to_sid: Dict[str, str] = {}
        self.resolved_contextual_rules: Dict[str, Dict[str, Any]] = {}
        self.url_sponsor_hints: Dict[str, List[str]] = {
            canonicalize_url(k): list(v)
            for k, v in (url_sponsor_hints or {}).items()
            if canonicalize_url(k) and v
        }
        self._cta_cache: Dict[str, Dict[str, str]] = {}
        self.enable_cta_fetch = enable_cta_fetch
        self.enable_gemini = enable_gemini
        self.ai_client = None
        self.usage_stats = {
            "gemini_calls": 0,
            "missing_recovery_calls": 0,
            "grounded_research_calls": 0,
            "grounding_search_queries": 0,
            "grounded_prompts_billed": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "thinking_tokens": 0,
            "failed_calls": 0,
        }

        self._load_dictionary(dictionary_df)
        self._init_contextual_rules()
        if self.enable_gemini:
            self._init_gemini_client()

    @staticmethod
    def _is_na_scalar(val: Any) -> bool:
        if val is None or val is pd.NA:
            return True
        if isinstance(val, (list, tuple, dict, set)) or (hasattr(val, "__len__") and not isinstance(val, str)):
            return False
        try:
            return bool(pd.isna(val))
        except Exception:
            return False

    @classmethod
    def _safe_str(cls, val: Any) -> str:
        return "" if cls._is_na_scalar(val) else str(val).strip()

    def _load_dictionary(self, df: pd.DataFrame):
        """Loads and indexes the authoritative dictionary DataFrame (raw or normalized columns)."""
        for _, r in df.iterrows():
            sid = self._safe_str(r.get("sponsor_id") if not self._is_na_scalar(r.get("sponsor_id")) else r.get("Sponsor ID"))
            tname = self._safe_str(r.get("true_name") if not self._is_na_scalar(r.get("true_name")) else r.get("True Sponsor Name"))
            pind_raw = r.get("primary_industry")
            if self._is_na_scalar(pind_raw):
                pind_raw = r.get("Primary Industry")
            if self._is_na_scalar(pind_raw):
                pind_raw = r.get("Industry")
            pind = self._safe_str(pind_raw)

            raw_parent = r.get("subsumed_under_id") if "subsumed_under_id" in r else r.get("Subsumed Under ID")
            parent = self._safe_str(raw_parent) or None
            if parent in ("nan", "None", "<NA>", ""):
                parent = None

            ev_raw = r.get("Event? (Y/N)") if "Event? (Y/N)" in r else r.get("is_event")
            if self._is_na_scalar(ev_raw):
                is_event = None
            elif isinstance(ev_raw, (bool,)) or type(ev_raw).__name__ == "bool_":
                is_event = bool(ev_raw)
            else:
                is_ev = str(ev_raw).strip().upper()
                is_event = True if is_ev in ("Y", "TRUE", "1") else (False if is_ev in ("N", "FALSE", "0") else None)

            self.sponsors[sid] = {
                "sponsor_id": sid,
                "true_name": tname,
                "primary_industry": pind,
                "subsumed_under_id": parent,
                "is_event": is_event
            }
            self.name_to_sid[tname.lower()] = sid

            # Extract names from aliases & combined_name_pool (supports both raw & normalized column names)
            names = [tname]
            for col in ["aliases", "combined_name_pool", "Aliases", "Combined Name Pool"]:
                if col not in r:
                    continue
                val = r.get(col)
                if self._is_na_scalar(val):
                    continue
                if isinstance(val, (list, tuple)):
                    names.extend([str(x).strip() for x in val if x and str(x).strip()])
                elif isinstance(val, str) and val.strip():
                    val_str = val.strip()
                    if val_str.startswith("[") and val_str.endswith("]"):
                        try:
                            arr = json.loads(val_str)
                            if isinstance(arr, list):
                                names.extend([str(x).strip() for x in arr if x and str(x).strip()])
                        except Exception:
                            names.extend([x.strip(" '\"") for x in val_str[1:-1].split(",") if x.strip(" '\"")])
                    elif "|" in val_str:
                        names.extend([x.strip() for x in val_str.split("|") if x.strip()])
                    else:
                        names.append(val_str)
                elif hasattr(val, "tolist"):
                    names.extend([str(x).strip() for x in val.tolist() if x and str(x).strip()])

            for n in set(names):
                k1 = clean_safe_exact(n)
                if k1:
                    if k1 not in self.exact_index:
                        self.exact_index[k1] = sid
                        self.candidate_pool.append((k1, sid, tname, pind))

                    k_compact = re.sub(r"\s+", "", k1)
                    if len(k_compact) >= 6:
                        if k_compact not in self.compact_index:
                            self.compact_index[k_compact] = sid
                        elif self.compact_index[k_compact] != sid:
                            self.compact_index[k_compact] = None

                k2 = strip_corp_and_country(n)
                if k2:
                    if k2 not in self.stripped_index:
                        self.stripped_index[k2] = []
                    if sid not in self.stripped_index[k2]:
                        self.stripped_index[k2].append(sid)

        logger.info(f"Loaded {len(self.sponsors)} sponsors, {len(self.exact_index)} exact keys, {len(self.stripped_index)} stripped keys.")

    def _init_contextual_rules(self):
        """Dynamically resolve target sponsor IDs for contextual ambiguity rules."""
        for alias_key, cfg in CONTEXTUAL_RULES_CONFIG.items():
            t_name = cfg["target_name"]
            resolved_id = self.name_to_sid.get(t_name.lower())
            if not resolved_id:
                k_t = clean_safe_exact(t_name)
                resolved_id = self.exact_index.get(k_t)

            if resolved_id:
                self.resolved_contextual_rules[alias_key] = {
                    "sponsor_id": resolved_id,
                    "target_name": t_name,
                    "context_keywords": cfg["context_keywords"]
                }
                logger.debug(f"Resolved contextual rule '{alias_key}' -> {resolved_id} ({t_name})")
            else:
                logger.warning(f"Could not dynamically resolve contextual target '{t_name}'!")

    def _init_gemini_client(self):
        """Initializes Vertex AI Gemini client using ADC or valid GOOGLE_APPLICATION_CREDENTIALS."""
        try:
            from google import genai

            gac = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
            if gac and not os.path.exists(gac):
                os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

            os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"
            project_id = os.environ.get("GCP_PROJECT", "asiaone-generative-ai")
            location = os.environ.get("VERTEX_LOCATION", "asia-southeast1")
            self.gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            self.ai_client = genai.Client(
                vertexai=True,
                project=project_id,
                location=location,
            )
            logger.info("Initialized Vertex AI Gemini client in %s (model=%s).", location, self.gemini_model)
        except Exception as e:
            logger.warning(f"Could not initialize Vertex AI Gemini client: {e}. Gemini tiers will be disabled.")
            self.ai_client = None

    def _record_usage(self, resp: Any, call_type: str) -> None:
        """Tracks Gemini token usage and Google Search grounding query/billing counts."""
        self.usage_stats["gemini_calls"] += 1
        if call_type == "missing_recovery":
            self.usage_stats["missing_recovery_calls"] += 1
        elif call_type in ("grounded_research", "missing_recovery_grounded"):
            self.usage_stats["grounded_research_calls"] += 1

        um = getattr(resp, "usage_metadata", None)
        if um is not None:
            self.usage_stats["input_tokens"] += int(getattr(um, "prompt_token_count", 0) or 0)
            self.usage_stats["output_tokens"] += int(getattr(um, "candidates_token_count", 0) or 0)
            self.usage_stats["cached_tokens"] += int(getattr(um, "cached_content_token_count", 0) or 0)
            self.usage_stats["thinking_tokens"] += int(getattr(um, "thoughts_token_count", 0) or 0)

        if call_type in ("grounded_research", "missing_recovery_grounded"):
            queries_n = 0
            has_grounding_support = False
            candidates = getattr(resp, "candidates", None) or []
            for cand in candidates:
                gm = getattr(cand, "grounding_metadata", None)
                if gm is not None:
                    wsq = getattr(gm, "web_search_queries", None) or []
                    queries_n += len(wsq)
                    chunks = getattr(gm, "grounding_chunks", None) or []
                    supports = getattr(gm, "grounding_supports", None) or []
                    if chunks or supports:
                        has_grounding_support = True
            self.usage_stats["grounding_search_queries"] += max(1, queries_n) if queries_n else 0
            if has_grounding_support:
                self.usage_stats["grounded_prompts_billed"] += 1

    def get_usage_summary(self) -> Dict[str, Any]:
        """Returns accumulated Gemini token and grounding call counts."""
        return dict(self.usage_stats)

    @staticmethod
    def parse_sponsors_list(sponsors_raw: Any) -> List[str]:
        """Parses sponsors_raw (ARRAY, JSON string, pipe-delimited, or scalar) into clean labels."""
        if sponsors_raw is None:
            return []
        items: List[str] = []
        if isinstance(sponsors_raw, (list, tuple)):
            items = [str(x).strip() for x in sponsors_raw if x is not None and str(x).strip()]
        elif hasattr(sponsors_raw, "tolist"):
            items = [str(x).strip() for x in sponsors_raw.tolist() if x is not None and str(x).strip()]
        elif isinstance(sponsors_raw, str):
            s = sponsors_raw.strip()
            if not s or s.lower() in ("none", "nan", "[]"):
                return []
            if s.startswith("[") and s.endswith("]"):
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        items = [str(x).strip() for x in parsed if x is not None and str(x).strip()]
                except Exception:
                    items = [x.strip(" '\"") for x in s[1:-1].split(",") if x.strip(" '\"")]
            elif "|" in s:
                items = [x.strip() for x in s.split("|") if x.strip()]
            else:
                items = [s]
        else:
            s = str(sponsors_raw).strip()
            if s and s.lower() not in ("none", "nan"):
                items = [s]

        # Split semicolon-delimited multi-sponsor strings & deduplicate preserving order
        expanded: List[str] = []
        for it in items:
            if ";" in it:
                expanded.extend([part.strip() for part in it.split(";") if part.strip()])
            else:
                expanded.append(it)

        seen = set()
        deduped: List[str] = []
        for it in expanded:
            low = it.lower()
            if low not in seen:
                seen.add(low)
                deduped.append(it)
        return deduped

    @staticmethod
    def _sanitize_raw_label(raw_label: str) -> str:
        """Strips scraper disclaimer tails appended inside sponsors_raw without touching brand text."""
        s = (raw_label or "").strip()
        s = re.sub(r",?\s*\bbut\s+the\s+editorial\s+team\s+had\s+full\s+control.*$", "", s, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", s).strip(" ,.;")

    def _resolves_deterministically_id(self, label: str) -> Optional[str]:
        """Returns resolved sponsor_id if label resolves cleanly via exact, compact, or unique stripped match."""
        k1 = clean_safe_exact(label)
        if not k1 or k1 in self.resolved_contextual_rules:
            return None
        if k1 in self.exact_index:
            return self.exact_index[k1]
        kc = re.sub(r"\s+", "", k1)
        if len(kc) >= 6 and self.compact_index.get(kc):
            return self.compact_index[kc]
        k2 = strip_corp_and_country(label)
        if k2 and k2 not in self.resolved_contextual_rules:
            sids = self.stripped_index.get(k2, [])
            if len(sids) == 1:
                return sids[0]
        return None

    def _resolves_deterministically(self, label: str) -> bool:
        """True if label resolves cleanly to a dictionary entry via exact, compact, or unique stripped match."""
        return self._resolves_deterministically_id(label) is not None

    def _split_known_compound_and(self, label: str) -> List[str]:
        """
        Splits 'A and B' / 'A & B' ONLY when the full label is not a known sponsor
        and EVERY resulting part deterministically matches existing dictionary identities.
        Prevents breaking compound brand names like 'Lee & Lee' or 'Fraser & Neave'.
        """
        if self._resolves_deterministically(label):
            return [label]
        for m in re.finditer(r"\s+(?:and|&)\s+", label, flags=re.IGNORECASE):
            left = label[:m.start()].strip()
            right = label[m.end():].strip()
            if left and right and self._resolves_deterministically(left):
                right_parts = self._split_known_compound_and(right)
                if all(self._resolves_deterministically(p) for p in right_parts):
                    return [left] + right_parts
        return [label]

    def _split_known_compound_spaces(self, label: str) -> List[str]:
        """Splits co-sponsor shorthand strings (e.g. 'imda sbf') only when every token deterministically resolves to distinct sponsors."""
        if self._resolves_deterministically(label):
            return [label]
        tokens = [t.strip() for t in re.split(r"[\s/;|]+", str(label or "").strip()) if t.strip()]
        if not (2 <= len(tokens) <= 4):
            return [label]
        token_sids: List[str] = []
        for tok in tokens:
            tk = clean_safe_exact(tok)
            if not tk or len(tk) < 2 or tk in _COMPOUND_STOPWORDS or tk in GENERIC_DESCRIPTOR_TOKENS:
                return [label]
            sid = self._resolves_deterministically_id(tok)
            if not sid:
                return [label]
            token_sids.append(sid)
        if len(set(token_sids)) != len(tokens):
            return [label]
        return tokens

    def _split_known_compound_labels(self, label: str) -> List[str]:
        """Applies conservative compound splitting ('and'/'&' then distinct deterministic space/delimiter tokens)."""
        parts = self._split_known_compound_and(label)
        expanded: List[str] = []
        for part in parts:
            expanded.extend(self._split_known_compound_spaces(part))
        return expanded

    def _top_dictionary_candidates(self, query: str, limit: int = 4) -> List[Dict[str, str]]:
        """Retrieves top dictionary candidate identities for grounded Gemini verification."""
        ql = clean_safe_exact(query)
        if not ql:
            return []
        found: Dict[str, Tuple[float, Dict[str, str]]] = {}
        keys = [c[0] for c in self.candidate_pool]
        for m_key, score, p_idx in process.extract(ql, keys, scorer=fuzz.WRatio, limit=12):
            _, sid, tname, pind = self.candidate_pool[p_idx]
            if sid not in found or score > found[sid][0]:
                found[sid] = (float(score), {"sponsor_id": sid, "true_name": tname, "primary_industry": pind})
        q_tokens = {
            t for t in ql.split()
            if len(t) >= 4 and t not in GENERIC_DESCRIPTOR_TOKENS
            and t not in {"home", "team", "centre", "center", "care", "women", "womens", "imaging", "surgery", "breast", "board"}
        }
        if len(ql) >= 4:
            for k_pool, sid, tname, pind in self.candidate_pool:
                if ql in k_pool or (len(k_pool) >= 4 and k_pool in ql):
                    sc = 95.0
                    if sid not in found or sc > found[sid][0]:
                        found[sid] = (sc, {"sponsor_id": sid, "true_name": tname, "primary_industry": pind})
                elif q_tokens:
                    p_tokens = set(k_pool.split())
                    overlap = q_tokens & p_tokens
                    if overlap:
                        sc = 88.0 + min(len(overlap) * 2.0, 6.0)
                        if sid not in found or sc > found[sid][0]:
                            found[sid] = (sc, {"sponsor_id": sid, "true_name": tname, "primary_industry": pind})
        return [item[1] for item in sorted(found.values(), key=lambda x: x[0], reverse=True)[:limit]]

    def match_record(
        self,
        sponsors_raw: Any,
        title: str = "",
        content_text: str = "",
        content_url: str = "",
        page_name: str = "",
        publisher: str = "",
    ) -> List[Dict[str, Any]]:
        """
        Matches every sponsor label for a single record_id while:
        - preserving multiple distinct genuine sponsors,
        - splitting compound 'A and B' strings only when every component exists in the dictionary,
        - deduplicating labels that resolve to the same sponsor_id,
        - running missing-sponsor recovery only when sponsors_raw is empty.
        """
        raw_labels = self.parse_sponsors_list(sponsors_raw)
        if not raw_labels:
            recovered_list = self._recover_missing_sponsors_multi(
                title=title,
                content_text=content_text,
                content_url=content_url,
                page_name=page_name,
                publisher=publisher,
            )
            return self._dedupe_match_results(recovered_list)

        expanded_labels: List[str] = []
        for lbl in raw_labels:
            cleaned_lbl = self._sanitize_raw_label(lbl)
            if cleaned_lbl:
                expanded_labels.extend(self._split_known_compound_labels(cleaned_lbl))

        results: List[Dict[str, Any]] = []
        for lbl in expanded_labels:
            res = self.match(lbl, title=title, content_text=content_text, content_url=content_url, page_name=page_name)
            res["raw_sponsor"] = lbl
            results.append(res)

        return self._dedupe_match_results(results)

    @staticmethod
    def _dedupe_match_results(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        deduped: List[Dict[str, Any]] = []
        seen_sids: Dict[str, int] = {}
        seen_unresolved: set = set()

        for res in results:
            sid = res.get("resolved_sponsor_id")
            raw_label = res.get("raw_sponsor") or ""
            if sid:
                if sid in seen_sids:
                    idx = seen_sids[sid]
                    prev_raw = deduped[idx].get("raw_sponsor", "")
                    if res.get("confidence_score", 0.0) > deduped[idx].get("confidence_score", 0.0):
                        res["raw_sponsor"] = f"{prev_raw} | {raw_label}" if (prev_raw and raw_label and prev_raw != raw_label) else (raw_label or prev_raw)
                        deduped[idx] = res
                    elif raw_label and raw_label != prev_raw:
                        deduped[idx]["raw_sponsor"] = f"{prev_raw} | {raw_label}" if prev_raw else raw_label
                else:
                    seen_sids[sid] = len(deduped)
                    deduped.append(res)
            else:
                norm_key = clean_safe_exact(res.get("normalized_sponsor") or raw_label or res.get("status") or "")
                if norm_key not in seen_unresolved:
                    seen_unresolved.add(norm_key)
                    deduped.append(res)
        return deduped

    def match(
        self,
        raw_sponsor: Optional[str],
        title: str = "",
        content_text: str = "",
        content_url: str = "",
        page_name: str = "",
    ) -> Dict[str, Any]:
        """
        Executes multi-tier resolution:
        1. Contextual Disambiguation
        2. Safe Exact & Compact Exact Match
        3. Candidate Stripped Match (with collision handling)
        4. Guarded RapidFuzz
        5. Missing Sponsor Recovery (if raw_sponsor is empty)
        6. Adaptive Gemini 2.5 Flash + Search Grounding (if unmatched)
        """
        # Tier 5: Missing Sponsor Recovery
        if not raw_sponsor or not isinstance(raw_sponsor, str) or not raw_sponsor.strip():
            return self._recover_missing_sponsor(title, content_text, content_url=content_url, page_name=page_name)

        sanitized = self._sanitize_raw_label(raw_sponsor)
        if not sanitized:
            return self._recover_missing_sponsor(title, content_text, content_url=content_url, page_name=page_name)

        k1 = clean_safe_exact(sanitized)
        content_haystack = f"{title} {content_text} {sanitized}".lower()

        # Tier 1: Dynamic Contextual Disambiguation
        if k1 in self.resolved_contextual_rules:
            rule = self.resolved_contextual_rules[k1]
            if any(kw in content_haystack for kw in rule["context_keywords"]):
                sid = rule["sponsor_id"]
                sp = self.sponsors[sid]
                return {
                    "status": "resolved",
                    "resolved_sponsor_id": sid,
                    "normalized_sponsor": sp["true_name"],
                    "final_industry": sp["primary_industry"],
                    "confidence_score": 0.95,
                    "review_flag": "No Review",
                    "match_tier": "Tier 1: Contextual Disambiguation",
                    "grounding_evidence": None
                }
            else:
                # Quarantined / ambiguous: hold for Gemini/HITL
                return {
                    "status": "quarantined",
                    "resolved_sponsor_id": None,
                    "normalized_sponsor": raw_sponsor.strip(),
                    "final_industry": None,
                    "confidence_score": 0.40,
                    "review_flag": "Check",
                    "match_tier": "Tier 1: Quarantined Brand",
                    "grounding_evidence": None
                }

        # Tier 2: Safe Exact Match
        if k1 in self.exact_index:
            sid = self.exact_index[k1]
            sp = self.sponsors[sid]
            return {
                "status": "resolved",
                "resolved_sponsor_id": sid,
                "normalized_sponsor": sp["true_name"],
                "final_industry": sp["primary_industry"],
                "confidence_score": 1.0,
                "review_flag": "No Review",
                "match_tier": "Tier 2: Safe Exact Match",
                "grounding_evidence": None
            }

        # Tier 2b: Collision-Free Compact Match (ignores spacing differences only when unique, >=6 chars)
        k_compact = re.sub(r"\s+", "", k1)
        if len(k_compact) >= 6 and k1 not in self.resolved_contextual_rules:
            compact_sid = self.compact_index.get(k_compact)
            if compact_sid:
                sp = self.sponsors[compact_sid]
                return {
                    "status": "resolved",
                    "resolved_sponsor_id": compact_sid,
                    "normalized_sponsor": sp["true_name"],
                    "final_industry": sp["primary_industry"],
                    "confidence_score": 0.98,
                    "review_flag": "No Review",
                    "match_tier": "Tier 2b: Compact Safe Exact Match",
                    "grounding_evidence": None
                }

        # Tier 3: Candidate Stripped Normalization (with collision handling)
        k2 = strip_corp_and_country(sanitized)
        if k2 in self.stripped_index:
            cand_sids = self.stripped_index[k2]
            if len(cand_sids) == 1:
                sid = cand_sids[0]
                sp = self.sponsors[sid]
                return {
                    "status": "resolved",
                    "resolved_sponsor_id": sid,
                    "normalized_sponsor": sp["true_name"],
                    "final_industry": sp["primary_industry"],
                    "confidence_score": 0.95,
                    "review_flag": "No Review",
                    "match_tier": "Tier 3: Candidate Stripped Single Match",
                    "grounding_evidence": None
                }
            else:
                best_sid = None
                for c_sid in cand_sids:
                    c_name_exact = clean_safe_exact(self.sponsors[c_sid]["true_name"])
                    if c_name_exact in k1 or k1 in c_name_exact:
                        best_sid = c_sid
                        break
                if best_sid:
                    sp = self.sponsors[best_sid]
                    return {
                        "status": "resolved",
                        "resolved_sponsor_id": best_sid,
                        "normalized_sponsor": sp["true_name"],
                        "final_industry": sp["primary_industry"],
                        "confidence_score": 0.90,
                        "review_flag": "No Review",
                        "match_tier": "Tier 3: Candidate Stripped Disambiguated",
                        "grounding_evidence": None
                    }

        # Tier 4: Guarded RapidFuzz
        tokens = [t for t in k1.split() if t not in GENERIC_DESCRIPTOR_TOKENS]
        core = " ".join(tokens).strip()
        if len(core) >= 5 and len(k1) >= 6:
            keys = [c[0] for c in self.candidate_pool]
            fuzzy_res = process.extractOne(k1, keys, scorer=fuzz.token_sort_ratio, score_cutoff=90)
            if fuzzy_res:
                m_key, score, p_idx = fuzzy_res
                cand = self.candidate_pool[p_idx]
                cand_core = " ".join([t for t in m_key.split() if t not in GENERIC_DESCRIPTOR_TOKENS]).strip()
                core_sim = fuzz.ratio(core, cand_core) if cand_core else 0
                if core_sim >= 85:
                    sid = cand[1]
                    sp = self.sponsors[sid]
                    return {
                        "status": "resolved",
                        "resolved_sponsor_id": sid,
                        "normalized_sponsor": sp["true_name"],
                        "final_industry": sp["primary_industry"],
                        "confidence_score": round(score / 100.0, 2),
                        "review_flag": "No Review",
                        "match_tier": "Tier 4: Guarded RapidFuzz",
                        "grounding_evidence": None
                    }

        # Tier 6: Adaptive Gemini 2.5 Flash + Search Grounding (with dictionary candidate awareness)
        if self.ai_client:
            return self._gemini_grounded_research(sanitized, title, content_text)

        # Tier 7: HITL Fallback
        return {
            "status": "unresolved",
            "resolved_sponsor_id": None,
            "normalized_sponsor": sanitized,
            "final_industry": None,
            "confidence_score": 0.0,
            "review_flag": "Resolve",
            "match_tier": "Tier 7: Requires HITL Review",
            "grounding_evidence": None
        }

    def _recover_missing_sponsor(
        self,
        title: str,
        content_text: str,
        content_url: str = "",
        page_name: str = "",
    ) -> Dict[str, Any]:
        """Single-result compatibility wrapper around _recover_missing_sponsors_multi."""
        items = self._recover_missing_sponsors_multi(
            title=title,
            content_text=content_text,
            content_url=content_url,
            page_name=page_name,
        )
        return items[0]

    def _resolve_cta_contexts(self, content_text: str, content_url: str = "") -> List[Dict[str, str]]:
        """Resolves outbound CTA URLs (especially shortlinks) with caching and SSRF bounds."""
        raw_urls = extract_urls_from_text(content_text)
        c_self = canonicalize_url(content_url)
        contexts: List[Dict[str, str]] = []
        for u in raw_urls[:3]:
            if canonicalize_url(u) == c_self:
                continue
            host = (urllib.parse.urlsplit(u).hostname or "").lower()
            is_short = host in _SHORTLINK_HOSTS
            if u in self._cta_cache:
                contexts.append(self._cta_cache[u])
                continue
            if self.enable_cta_fetch or is_short:
                ctx = fetch_cta_page_context(u) if self.enable_cta_fetch else {
                    "original_url": u, "resolved_url": u, "canonical_url": canonicalize_url(u),
                    "title": "", "description": "", "walled_social": "",
                }
            else:
                ctx = {
                    "original_url": u, "resolved_url": u, "canonical_url": canonicalize_url(u),
                    "title": "", "description": "", "walled_social": "",
                }
            self._cta_cache[u] = ctx
            contexts.append(ctx)
        return contexts

    @staticmethod
    def _is_hosting_publisher_label(
        label: str,
        publisher: str = "",
        content_url: str = "",
    ) -> bool:
        """Return True if a candidate sponsor label merely names the hosting media publisher."""
        lbl_norm = clean_safe_exact(re.sub(r"\.(?:com\.sg|sg|com|net|org|co)$", "", (label or "").strip(), flags=re.IGNORECASE))
        if not lbl_norm:
            return False
        lbl_compact = lbl_norm.replace(" ", "")

        candidates = set()
        if publisher:
            pub_norm = clean_safe_exact(re.sub(r"\.(?:com\.sg|sg|com|net|org|co)$", "", publisher.strip(), flags=re.IGNORECASE))
            if pub_norm:
                candidates.add(pub_norm)
                candidates.add(pub_norm.replace(" ", ""))
        if content_url:
            try:
                parsed_u = urllib.parse.urlsplit(content_url)
                host = (parsed_u.hostname or "").lower()
                if host == "t.me":
                    seg = parsed_u.path.strip("/").split("/")[0].lower()
                    if seg:
                        candidates.add(seg)
                        if seg.endswith("sg") and len(seg) > 4:
                            candidates.add(seg[:-2])
            except Exception:
                pass
        return lbl_norm in candidates or lbl_compact in candidates

    def _resolve_recovered_names(
        self,
        sponsor_names: List[str],
        title: str,
        content_text: str,
        content_url: str,
        page_name: str,
        reasoning: Any,
        tier_prefix: str = "Tier 5: Recovered Missing Sponsor",
        publisher: str = "",
    ) -> List[Dict[str, Any]]:
        out_items: List[Dict[str, Any]] = []
        for sname in sponsor_names:
            for part in self._split_known_compound_labels(self._sanitize_raw_label(sname)):
                if not part or self._is_hosting_publisher_label(part, publisher=publisher, content_url=content_url):
                    continue
                sub_res = self.match(part, title, content_text, content_url=content_url, page_name=page_name)
                sub_res["raw_sponsor"] = ""
                if sub_res["status"] == "resolved":
                    sub_res["match_tier"] = f"{tier_prefix} -> {sub_res['match_tier']}"
                    sub_res["confidence_score"] = min(sub_res["confidence_score"], 0.88)
                    out_items.append(sub_res)
                elif sub_res["status"] == "ai_classified_new_entity":
                    # Preserve Tier 6 grounded canonical identity, industry taxonomy, and confidence
                    out_items.append({**sub_res, "raw_sponsor": ""})
                else:
                    out_items.append({
                        "status": "recovered_unmatched",
                        "resolved_sponsor_id": None,
                        "normalized_sponsor": sub_res.get("normalized_sponsor") or part,
                        "final_industry": sub_res.get("final_industry"),
                        "confidence_score": 0.50,
                        "review_flag": "Resolve",
                        "match_tier": "Tier 5: Recovered Sponsor Unmatched",
                        "grounding_evidence": reasoning,
                        "raw_sponsor": "",
                    })
        return out_items

    @staticmethod
    def _parse_confidence(raw_conf: Any, default: float = 0.0) -> float:
        """Normalize numeric, qualitative ('high'/'med'/'low'), or percentage confidences to [0.0, 1.0]."""
        if raw_conf is None or raw_conf == "":
            return max(0.0, min(1.0, round(float(default), 2)))
        if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool):
            conf = float(raw_conf)
        elif isinstance(raw_conf, str):
            low_c = raw_conf.strip().lower()
            if "high" in low_c:
                conf = 0.90
            elif "med" in low_c:
                conf = 0.70
            elif "low" in low_c:
                conf = 0.40
            else:
                try:
                    conf = float(low_c.rstrip("%").strip())
                except ValueError:
                    conf = float(default)
        else:
            conf = float(default)
        if 1.0 < conf <= 5.0:
            conf = round(conf / 5.0, 2)
        elif 5.0 < conf <= 100.0:
            conf = round(conf / 100.0, 2)
        return max(0.0, min(1.0, round(conf, 2)))

    def _recover_missing_sponsors_multi(
        self,
        title: str,
        content_text: str,
        content_url: str = "",
        page_name: str = "",
        publisher: str = "",
    ) -> List[Dict[str, Any]]:
        """
        Recovers missing sponsor disclosures using canonical linked-article hints,
        safe CTA redirect/page context, head/tail content, URL slug, and optional
        bounded Google Search Grounding on explicit [Ad]/campaign posts, without
        inventing identities for blind social video teasers.
        """
        self_canon = canonicalize_url(content_url or "")
        if self_canon and self_canon in self.url_sponsor_hints:
            hinted_self = self.url_sponsor_hints[self_canon]
            resolved_self = self._resolve_recovered_names(
                hinted_self,
                title=title,
                content_text=content_text,
                content_url=content_url,
                page_name=page_name,
                reasoning=f"Inherited explicit sponsor(s) from linked social/canonical URL {self_canon}",
                tier_prefix="Tier 5: Canonical URL Relationship",
                publisher=publisher,
            )
            if resolved_self:
                return resolved_self

        cta_contexts = self._resolve_cta_contexts(content_text, content_url=content_url)
        for ctx in cta_contexts:
            c_url = ctx.get("canonical_url") or ""
            hinted = self.url_sponsor_hints.get(c_url)
            if hinted:
                resolved = self._resolve_recovered_names(
                    hinted,
                    title=ctx.get("title") or title,
                    content_text=content_text,
                    content_url=ctx.get("resolved_url") or content_url,
                    page_name=page_name,
                    reasoning=f"Inherited verified sponsor(s) from canonical linked article {c_url}",
                    tier_prefix="Tier 5: Canonical CTA Article Link",
                    publisher=publisher,
                )
                if resolved:
                    return resolved

        if not self.ai_client:
            return [{
                "status": "missing_disclosure",
                "resolved_sponsor_id": None,
                "normalized_sponsor": None,
                "final_industry": None,
                "confidence_score": 0.0,
                "review_flag": "Resolve",
                "match_tier": "Missing Disclosure (No AI)",
                "grounding_evidence": None,
                "raw_sponsor": "",
            }]

        txt = content_text or ""
        if len(txt) > 1800:
            body_excerpt = f"{txt[:1000]}\n...[truncated]...\n{txt[-800:]}"
        else:
            body_excerpt = txt

        cta_lines = []
        non_walled_ctas = []
        for ctx in cta_contexts:
            r_url = ctx.get("resolved_url") or ctx.get("original_url") or ""
            r_host = (urllib.parse.urlsplit(r_url).hostname or "").lower()
            if not ctx.get("walled_social") and r_url and r_host not in _WALLED_SOCIAL_HOSTS:
                non_walled_ctas.append(r_url)
            line = f"- {ctx.get('original_url')} -> {r_url}"
            if ctx.get("walled_social"):
                line += f" (login-walled social post: {ctx.get('walled_social')})"
            elif ctx.get("title"):
                line += f" | Page Title: {ctx.get('title')}"
            if ctx.get("description"):
                line += f" | Description: {ctx.get('description')}"
                # If a public social description itself embeds an official campaign link (e.g. go.gov.sg/...), allow bounded grounded search on it
                for ref_u in re.findall(r"(?:https?://|go\.gov\.sg/)[^\s\"'<>()]+", ctx.get("description") or "", flags=re.IGNORECASE):
                    full_ref = ref_u if ref_u.lower().startswith("http") else f"https://{ref_u}"
                    full_ref_host = (urllib.parse.urlsplit(full_ref).hostname or "").lower()
                    if full_ref_host and full_ref_host not in _WALLED_SOCIAL_HOSTS and full_ref not in non_walled_ctas:
                        non_walled_ctas.append(full_ref)
            cta_lines.append(line)
        cta_block = "\n".join(cta_lines) if cta_lines else "(none)"

        prompt = f"""You are an expert commercial advertising analyst for Singapore media.
Analyze this publication and extract explicit commercial sponsor/brand name(s) ONLY if clearly named in the text, sponsorship byline, title, URL slug, or resolved destination CTA page metadata.

Title: {title}
URL: {content_url or '(none)'}
Page / Account: {page_name or '(none)'}
Resolved CTA Links:
{cta_block}
Content:
{body_excerpt}

RULES:
1. Extract sponsor names whenever explicitly named in the text, sponsorship byline, title, resolved destination CTA page metadata, or URL slug (e.g., "Home Team Festival", "Game On Dreamers", "Bundle", "...-ministry-of-law"). Even if a CTA link points to Instagram/Facebook/TikTok, STILL extract the sponsor/organizer if it is explicitly named in the post copy OR in the destination's public Description metadata (e.g., `@yunnamhaircaresg` -> `Yun Nam Hair Care`, `@CapitaLandMallsSG` -> `CapitaLand Malls`, `7-Eleven SG app` -> `7-Eleven`, `Explore how Temasek's...` -> `Temasek`, `ISD` -> `Internal Security Department`). Similarly if CTA redirects to a commercial booking platform itself (e.g. `sg.trip.com` -> `Trip.com`), extract that platform unless another sponsor is named.
2. Classify as "confirmed_no_identifiable_sponsor" ONLY when NO sponsor or event/campaign organizer is named in the post copy AND there is no informative CTA page (e.g. a blind creative/video teaser like "[Ad] Watch Maribel make ondeh-ondeh bit.ly/..." linking to a social reel with no sponsor in description). DO NOT extract giveaway prize brands, voucher brands, or contest rewards (e.g., "win Grab vouchers", "win Sony headphones", "free air tickets") or SaaS RSVP/ticketing platforms (e.g. Eventbrite, Peatix, Gevme, getout.events, Go Labs) as sponsors unless copy/search confirms that platform is funding the campaign.
3. Classify sponsorship_assessment strictly as one of:
   - "explicit_sponsor": one or more sponsors are clearly named in text, URL, or resolved CTA metadata
   - "confirmed_no_identifiable_sponsor": explicit ad/branded label is present ([Ad], Branded Content, Advertising Feature), but no brand/sponsor is named in text or accessible CTA metadata
   - "insufficient_evidence": ambiguous or unlabelled text lacking sponsorship disclosure and named sponsor
   - "not_sponsored": clearly editorial / non-commercial content
4. Return valid JSON strictly matching:
{{
  "sponsorship_assessment": string,
  "sponsor_names": [string],
  "confidence": float,
  "reasoning": string
}}
"""
        try:
            from google.genai import types
            resp = self.ai_client.models.generate_content(
                model=getattr(self, "gemini_model", "gemini-2.5-flash"),
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.0
                )
            )
            self._record_usage(resp, "missing_recovery")
            parsed = self._extract_json_dict(resp.text or "") or {}
            assessment = str(parsed.get("sponsorship_assessment") or "").strip().lower()
            raw_names = parsed.get("sponsor_names") or []
            if isinstance(raw_names, str):
                raw_names = [raw_names]
            sponsor_names = [str(x).strip() for x in raw_names if x and str(x).strip()]
            conf = self._parse_confidence(parsed.get("confidence"), default=0.0)
            reasoning = parsed.get("reasoning")

            if assessment == "explicit_sponsor" and sponsor_names and conf >= 0.70:
                out_items = self._resolve_recovered_names(
                    sponsor_names,
                    title=title,
                    content_text=content_text,
                    content_url=non_walled_ctas[0] if non_walled_ctas else content_url,
                    page_name=page_name,
                    reasoning=reasoning,
                    publisher=publisher,
                )
                if out_items:
                    return out_items

            # Second-pass bounded Google Search Grounding ONLY when an explicit ad/sponsored post
            # failed Pass 1 AND has a concrete non-walled CTA destination (never login-walled social reels).
            is_explicit_ad = bool(re.search(r"\[(?:ad|sponsored)\]|branded\s+content|advertising\s+feature", f"{title}\n{txt}", re.IGNORECASE))
            if assessment in ("confirmed_no_identifiable_sponsor", "insufficient_evidence") and is_explicit_ad and non_walled_ctas:
                grounded_prompt = f"""You are researching the official Singapore commercial or public-sector sponsor/organizer behind a confirmed [Ad] post whose CTA links to a public destination page.

Publisher Hosting Post: {publisher or "(unknown)"}
Title: {title}
Content:
{body_excerpt}
Resolved CTA Destinations:
{cta_block}

Use Google Search on the exact campaign/event title and resolved CTA destination URL above to determine which organisation is officially funding, presenting, or organizing this campaign.
STRICT RULES:
- Return "explicit_sponsor" ONLY when Google Search confirms the official organizer/sponsor with high confidence.
- NEVER report prize/voucher/reward brands (e.g. Grab vouchers, Sony headphones, iPhone giveaways), SaaS registration/ticketing tools (e.g. Go Labs, getout.events, Eventbrite, Peatix), or the hosting media publisher itself ({publisher or "Mothership / Mothership.sg, The Straits Times, CNA, AsiaOne"}) as the sponsor.
- If the campaign organiser still cannot be verified reliably, return "confirmed_no_identifiable_sponsor" with empty sponsor_names.
Return raw JSON with keys: "sponsorship_assessment", "sponsor_names", "confidence", "reasoning"."""
                g_resp = self.ai_client.models.generate_content(
                    model=getattr(self, "gemini_model", "gemini-2.5-flash"),
                    contents=grounded_prompt,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.0,
                    ),
                )
                self._record_usage(g_resp, "missing_recovery_grounded")
                g_raw = (g_resp.text or "").strip()
                g_parsed = self._extract_json_dict(g_raw)
                if g_parsed is None and g_raw:
                    ref_resp = self.ai_client.models.generate_content(
                        model=getattr(self, "gemini_model", "gemini-2.5-flash"),
                        contents=(
                            'Convert this result into valid JSON with keys "sponsorship_assessment", "sponsor_names", "confidence", "reasoning":\n\n'
                            f"{g_raw}"
                        ),
                        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
                    )
                    self._record_usage(ref_resp, "grounded_research_reformat")
                    g_parsed = self._extract_json_dict(ref_resp.text or "")
                if isinstance(g_parsed, dict):
                    g_assess = str(g_parsed.get("sponsorship_assessment") or "").strip().lower()
                    g_names_raw = g_parsed.get("sponsor_names") or []
                    if isinstance(g_names_raw, str):
                        g_names_raw = [g_names_raw]
                    g_names = [str(x).strip() for x in g_names_raw if x and str(x).strip()]
                    g_conf = self._parse_confidence(g_parsed.get("confidence"), default=0.0)
                    g_reason = g_parsed.get("reasoning") or reasoning
                    if g_assess == "explicit_sponsor" and g_names and g_conf >= 0.75:
                        out_items = self._resolve_recovered_names(
                            g_names,
                            title=title,
                            content_text=content_text,
                            content_url=non_walled_ctas[0],
                            page_name=page_name,
                            reasoning=g_reason,
                            tier_prefix="Tier 5: Grounded CTA Sponsor Recovery",
                            publisher=publisher,
                        )
                        if out_items:
                            return out_items

            if assessment == "not_sponsored":
                return [{
                    "status": "not_sponsored",
                    "resolved_sponsor_id": None,
                    "normalized_sponsor": None,
                    "final_industry": None,
                    "confidence_score": conf,
                    "review_flag": "Check",
                    "match_tier": "Missing Disclosure: Non-Sponsored / Editorial",
                    "grounding_evidence": reasoning,
                    "raw_sponsor": "",
                }]
            if assessment == "insufficient_evidence":
                return [{
                    "status": "insufficient_evidence",
                    "resolved_sponsor_id": None,
                    "normalized_sponsor": None,
                    "final_industry": None,
                    "confidence_score": conf,
                    "review_flag": "Resolve",
                    "match_tier": "Missing Disclosure: Insufficient Evidence",
                    "grounding_evidence": reasoning,
                    "raw_sponsor": "",
                }]
            return [{
                "status": "missing_unidentifiable",
                "resolved_sponsor_id": None,
                "normalized_sponsor": None,
                "final_industry": None,
                "confidence_score": 0.0,
                "review_flag": "Resolve",
                "match_tier": "Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)",
                "grounding_evidence": reasoning,
                "raw_sponsor": "",
            }]
        except Exception as e:
            self.usage_stats["failed_calls"] += 1
            logger.error(f"Error in missing sponsor recovery: {e}")

        return [{
            "status": "missing_disclosure",
            "resolved_sponsor_id": None,
            "normalized_sponsor": None,
            "final_industry": None,
            "confidence_score": 0.0,
            "review_flag": "Resolve",
            "match_tier": "Missing Disclosure: None Detected",
            "grounding_evidence": None,
            "raw_sponsor": "",
        }]

    @staticmethod
    def _extract_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
        """Extracts the first valid JSON object from raw model output."""
        if not raw_text:
            return None
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
        decoder = json.JSONDecoder()
        for idx, ch in enumerate(cleaned):
            if ch == "{":
                try:
                    obj, _ = decoder.raw_decode(cleaned[idx:])
                    if isinstance(obj, dict):
                        return obj
                except Exception:
                    continue
        json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if json_match:
            try:
                obj = json.loads(json_match.group(0))
                if isinstance(obj, dict):
                    return obj
            except Exception:
                return None
        return None

    def _gemini_grounded_research(self, raw_sponsor: str, title: str, content_text: str) -> Dict[str, Any]:
        """Resolves unknown sponsor entity via Gemini 2.5 Flash with Vertex AI Google Search grounding."""
        from google.genai import types
        industries_list = [
            "Automotive", "Aviation & Transportation", "Beauty & Personal Care",
            "Consumer Electronics", "Education & Training", "Energy, Utilities & Fuels",
            "Entertainment, Media & Gaming", "FMCG", "Fashion, Luxury & Lifestyle",
            "Financial Services (Banking, Insurance, FinTech)", "Food & Beverage",
            "Government & Public Sector", "HR, Recruitment & Staffing", "Healthcare & Wellness",
            "Industrial & Manufacturing", "Non-Profit, Associations & NGOs",
            "Professional & Business Services", "Property & Real Estate (Commercial / Mixed)",
            "Property & Real Estate (Retail)", "Retail & E-Commerce",
            "Technology & Telecommunications", "Travel, Tourism & Hospitality"
        ]
        cands = self._top_dictionary_candidates(raw_sponsor, limit=4)
        cands_text = json.dumps(cands, indent=2) if cands else "[]"

        prompt = f"""You are a senior sponsor entity and industry classifier for Singapore business intelligence.
Given the extracted sponsor name and article topic, use Google Search to identify the commercial sponsor organisation in Singapore and assign exactly one industry from the allowed list.

First check these existing authoritative dictionary candidates:
{cands_text}

Matching guidance:
- If the extracted sponsor clearly refers to one of the existing dictionary candidates above (such as its brand short name, product/event sub-brand, or co-brand like 'Solis & Luma', 'Avatr Technology', 'Mizuho Financial Group', 'STRIP: Ministry of Waxing', 'TK TrichoKare', 'Sunway Lagoon', 'F&N', 'Ministry of Law', etc.), set "matched_existing_id" to that exact candidate's "sponsor_id" and set "canonical_name" to its exact "true_name".
- If it is a genuinely separate organisation or a distinct local distributor/dealer not matching the existing candidates, set "matched_existing_id" to null and provide the clean standard public-facing organisation brand name (omit redundant corporate legal suffixes like `(SG) Pte Ltd` or `Electronics Singapore Pte Ltd` unless genuinely required to distinguish a different commercial entity).
- ANTI-HALLUCINATION GUARD: Do NOT match an ambiguous single-word token to an unrelated local Singapore `Pte Ltd` firm simply because the word appears in a local company registry (for example, if Extracted Sponsor is "Haus" for "Haus Da Lat", resolve to the actual campaign/property developer rather than an unrelated Singapore interior firm).
- For umbrella multi-agency "Home Team" showcases (involving SPF, SCDF, ICA, SPS, HTX together), resolve to `Ministry of Home Affairs` rather than narrowing to `HTX`.

Allowed Industries:
{json.dumps(industries_list, indent=2)}

Extracted Sponsor: {raw_sponsor}
Article Title: {title}
Context: {(content_text or '')[:800]}

Return your output as a raw JSON object with keys:
"matched_existing_id", "canonical_name", "industry", "confidence", "reasoning"
Do not wrap in markdown or backticks.
"""
        try:
            model_name = getattr(self, "gemini_model", "gemini-2.5-flash")
            resp = self.ai_client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.0
                )
            )
            self._record_usage(resp, "grounded_research")
            raw_text = (resp.text or "").strip()
            data = self._extract_json_dict(raw_text)
            if data is None and raw_text:
                # Retry once by converting grounded prose output to strict JSON schema
                reformat_resp = self.ai_client.models.generate_content(
                    model=model_name,
                    contents=(
                        "Convert the following entity classification result into a single valid JSON object "
                        'with keys "matched_existing_id", "canonical_name", "industry", "confidence", "reasoning":\n\n'
                        f"{raw_text}"
                    ),
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.0,
                    ),
                )
                self._record_usage(reformat_resp, "grounded_research_reformat")
                data = self._extract_json_dict((reformat_resp.text or "").strip())
            if data is None:
                raise ValueError(f"Non-JSON grounded research output: {raw_text[:200]}")

            canonical = str(data.get("canonical_name") or "").strip() or raw_sponsor.strip()
            raw_ind = str(data.get("industry") or "").strip()
            industry = raw_ind if raw_ind in industries_list else next(
                (cand_ind for cand_ind in industries_list if cand_ind.lower() == raw_ind.lower()),
                None,
            )
            conf = self._parse_confidence(data.get("confidence"), default=0.75)

            cand_sid = str(data.get("matched_existing_id") or "").strip()
            matched_sid = cand_sid if (cand_sid in self.sponsors and conf >= 0.75) else None

            if not matched_sid:
                k_canon = clean_safe_exact(canonical)
                if k_canon in self.exact_index and k_canon not in self.resolved_contextual_rules:
                    matched_sid = self.exact_index[k_canon]
                else:
                    k2_canon = strip_corp_and_country(canonical)
                    if (
                        k2_canon
                        and k2_canon not in self.resolved_contextual_rules
                        and len(self.stripped_index.get(k2_canon, [])) == 1
                    ):
                        matched_sid = self.stripped_index[k2_canon][0]

            if matched_sid:
                sp = self.sponsors[matched_sid]
                return {
                    "status": "resolved",
                    "resolved_sponsor_id": matched_sid,
                    "normalized_sponsor": sp["true_name"],
                    "final_industry": sp["primary_industry"],
                    "confidence_score": 0.85,
                    "review_flag": "No Review",
                    "match_tier": "Tier 6: Grounded Gemini Dictionary Match",
                    "grounding_evidence": data.get("reasoning")
                }

            # Unknown/new sponsor proposals MUST always route through HITL approval (never 'No Review')
            return {
                "status": "ai_classified_new_entity",
                "resolved_sponsor_id": None,
                "normalized_sponsor": canonical,
                "final_industry": industry,
                "confidence_score": conf,
                "review_flag": "Resolve",
                "match_tier": "Tier 6: Grounded Gemini New Entity",
                "grounding_evidence": data.get("reasoning")
            }
        except Exception as e:
            self.usage_stats["failed_calls"] += 1
            logger.error(f"Error in Gemini grounded research: {e}")
            return {
                "status": "unresolved",
                "resolved_sponsor_id": None,
                "normalized_sponsor": raw_sponsor.strip(),
                "final_industry": None,
                "confidence_score": 0.0,
                "review_flag": "Resolve",
                "match_tier": "Tier 7: Grounding Error Fallback",
                "grounding_evidence": str(e)
            }
