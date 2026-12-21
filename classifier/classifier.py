"""
BIM V3.0 Unified Sponsor Classifier.
Replaces legacy multi-agent classifier with a streamlined, dictionary-first pipeline:
1. Exact normalized dictionary match against branded_content.dictionary (Tier 1: Safe Exact Match)
2. Stripped corporate/country single candidate match (Tier 2: Candidate Stripped Single Match)
3. RapidFuzz candidate matching score >= 85% (Tier 3: RapidFuzz Candidate Match)
4. Gemini 2.5 Flash fallback for new/unresolved brands (Tier 4: Grounded AI New Entity)
5. Unresolved human review routing (Tier 5: Requires HITL Review)
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
import urllib.parse
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
from rapidfuzz import fuzz, process

from classifier.ai_classifier import (
    CANONICAL_INDUSTRIES,
    classify_new_brand,
    recover_missing_sponsor,
    verify_candidate_match,
)

logger = logging.getLogger("bim_classifier")

SHORTLINK_HOSTS = {
    "bit.ly", "tinyurl.com", "t.co", "ow.ly", "goo.gl", "buff.ly",
    "is.gd", "rb.gy", "cutt.ly", "shorturl.at", "str.sg",
    "cna.asia", "bt.sg", "tsl.to", "asia1.news",
}

_RESOLVED_URL_CACHE: Dict[str, str] = {}


def resolve_shortlink(url: str, timeout_s: float = 4.0) -> str:
    """Follows redirects for known shortlink services to uncover the landing URL."""
    u = str(url or "").strip().rstrip(".,;!)")
    if not u or not u.startswith("http"):
        return u
    if u in _RESOLVED_URL_CACHE:
        return _RESOLVED_URL_CACHE[u]
    try:
        p = urllib.parse.urlsplit(u)
        host = p.netloc.lower().replace("www.", "")
        if any(h in host for h in SHORTLINK_HOSTS):
            import httpx
            with httpx.Client(follow_redirects=True, timeout=timeout_s, headers={"User-Agent": "Mozilla/5.0"}) as c:
                resp = c.head(u)
                final_u = str(resp.url)
                _RESOLVED_URL_CACHE[u] = final_u
                return final_u
    except Exception as e:
        logger.debug(f"Could not resolve shortlink '{u}': {e}")
    except Exception as e:
        logger.debug(f"Could not resolve shortlink '{u}': {e}")
    _RESOLVED_URL_CACHE[u] = u
    return u

CORP_SUFFIXES = [
    "pte ltd", "pte. ltd.", "pte", "ltd", "limited", "sdn bhd", "sdn. bhd.",
    "inc", "inc.", "corp", "corporation", "llc", "gmbh", "co.", "co", "plc",
    "holdings", "group", "services", "partners", "international"
]

COUNTRY_SUFFIXES = [
    "singapore", "sg", "malaysia", "my", "asia", "global", "sea", "apac"
]


def clean_safe_exact(text: Any) -> str:
    """Produces collision-safe normalized alphanumeric key for exact dictionary lookup."""
    if not text or pd.isna(text):
        return ""
    s = str(text).strip()
    s = unicodedata.normalize("NFKD", s)
    s = s.lower()
    s = re.sub(r"[\u2018\u2019\u201c\u201d\"']", "", s)
    s = re.sub(r"[^\w\s]", " ", s)
    tokens = s.split()
    return " ".join(tokens)


def strip_corp_and_country(text: Any) -> str:
    """Strips corporate legal entities and country tokens for candidate matching."""
    s = clean_safe_exact(text)
    if not s:
        return ""
    tokens = s.split()
    filtered = []
    for tok in tokens:
        if tok in CORP_SUFFIXES or tok in COUNTRY_SUFFIXES:
            continue
        filtered.append(tok)
    res = " ".join(filtered)
    # Also strip whole multi-word suffixes if at end
    for cs in CORP_SUFFIXES:
        if res.endswith(f" {cs}"):
            res = res[: -len(f" {cs}")].strip()
    return res


def _is_na_scalar(val: Any) -> bool:
    if val is None or val is pd.NA:
        return True
    if isinstance(val, (list, tuple, dict, set)) or (hasattr(val, "__len__") and not isinstance(val, str)):
        return False
    try:
        return bool(pd.isna(val))
    except Exception:
        return False


class SponsorDictionary:
    """In-memory indexed dictionary for O(1) exact and candidate lookups."""

    def __init__(self):
        self.sponsors: Dict[str, Dict[str, Any]] = {}
        self.exact_index: Dict[str, str] = {}
        self.stripped_index: Dict[str, List[str]] = {}
        self.candidate_pool: List[Tuple[str, str, str, str]] = []  # (key, sid, true_name, primary_industry)

    def load_from_dataframe(self, df: pd.DataFrame) -> None:
        """Loads and indexes dictionary from BigQuery DataFrame."""
        for _, r in df.iterrows():
            sid = str(r.get("sponsor_id") or "").strip()
            tname = str(r.get("true_name") or "").strip()
            pind = str(r.get("primary_industry") or "").strip()
            if not sid or not tname:
                continue

            self.sponsors[sid] = {
                "sponsor_id": sid,
                "true_name": tname,
                "primary_industry": pind,
            }

            names = [tname]
            for col in ["aliases", "combined_name_pool"]:
                val = r.get(col)
                if _is_na_scalar(val):
                    continue
                if isinstance(val, (list, tuple)):
                    names.extend([str(x).strip() for x in val if x])
                elif isinstance(val, str) and val.strip():
                    val_str = val.strip()
                    if val_str.startswith("[") and val_str.endswith("]"):
                        try:
                            arr = json.loads(val_str)
                            if isinstance(arr, list):
                                names.extend([str(x).strip() for x in arr if x])
                        except Exception:
                            names.extend([x.strip(" '\"") for x in val_str[1:-1].split(",") if x.strip(" '\"")])
                    elif "|" in val_str:
                        names.extend([x.strip() for x in val_str.split("|") if x.strip()])
                    else:
                        names.append(val_str)

            for n in set(names):
                k1 = clean_safe_exact(n)
                if k1:
                    if k1 not in self.exact_index:
                        self.exact_index[k1] = sid
                        self.candidate_pool.append((k1, sid, tname, pind))

                k2 = strip_corp_and_country(n)
                if k2 and len(k2) >= 3:
                    if k2 not in self.stripped_index:
                        self.stripped_index[k2] = []
                    if sid not in self.stripped_index[k2]:
                        self.stripped_index[k2].append(sid)

        logger.info(
            f"Indexed SponsorDictionary: {len(self.sponsors)} sponsors, "
            f"{len(self.exact_index)} exact keys, {len(self.stripped_index)} stripped keys."
        )


def load_dictionary(client_or_df: Any) -> SponsorDictionary:
    """Helper to initialize SponsorDictionary from bigquery.Client or existing DataFrame."""
    dictionary = SponsorDictionary()
    if isinstance(client_or_df, pd.DataFrame):
        dictionary.load_from_dataframe(client_or_df)
    else:
        # Assume bigquery.Client
        query = "SELECT sponsor_id, true_name, primary_industry, aliases, combined_name_pool FROM `asiaone-generative-ai.branded_content.dictionary`"
        rows = [dict(r) for r in client_or_df.query(query).result()]
        df = pd.DataFrame(rows)
        dictionary.load_from_dataframe(df)
    return dictionary


def classify_sponsor(
    raw_sponsor: str,
    dictionary: SponsorDictionary,
    title: str = "",
    content_text: str = "",
    ai_fallback: bool = True,
) -> Dict[str, Any]:
    """
    Classifies a single raw sponsor string through the 4-tier pipeline.
    Returns:
    {
        'resolved_sponsor_id': Optional[str],
        'normalized_sponsor': Optional[str],
        'final_industry': Optional[str],
        'confidence_score': float,
        'review_flag': str ('No Review' | 'Resolve'),
        'method': str,
        'grounding_evidence': Optional[str]
    }
    """
    raw_clean = str(raw_sponsor or "").strip()
    if not raw_clean:
        return {
            "resolved_sponsor_id": None,
            "normalized_sponsor": None,
            "final_industry": None,
            "confidence_score": 0.0,
            "review_flag": "Resolve",
            "method": "Missing Sponsor",
            "grounding_evidence": None,
        }

    # Tier 1: Safe Exact Match
    k_exact = clean_safe_exact(raw_clean)
    if k_exact in dictionary.exact_index:
        sid = dictionary.exact_index[k_exact]
        sp = dictionary.sponsors[sid]
        return {
            "resolved_sponsor_id": sid,
            "normalized_sponsor": sp["true_name"],
            "final_industry": sp["primary_industry"],
            "confidence_score": 1.0,
            "review_flag": "No Review",
            "method": "Tier 1: Safe Exact Match",
            "grounding_evidence": f"Exact dictionary match on key '{k_exact}'",
        }

    # Tier 2: Candidate Stripped Single Match
    k_strip = strip_corp_and_country(raw_clean)
    if k_strip and len(k_strip) >= 3 and k_strip in dictionary.stripped_index:
        sids = dictionary.stripped_index[k_strip]
        if len(sids) == 1:
            sid = sids[0]
            sp = dictionary.sponsors[sid]
            return {
                "resolved_sponsor_id": sid,
                "normalized_sponsor": sp["true_name"],
                "final_industry": sp["primary_industry"],
                "confidence_score": 0.95,
                "review_flag": "No Review",
                "method": "Tier 2: Candidate Stripped Single Match",
                "grounding_evidence": f"Stripped single candidate match on key '{k_strip}'",
            }

    # Tier 3: RapidFuzz Candidate Retrieval & Context-Grounded AI Verification
    # Fuzzy matching ONLY retrieves candidates; it does NOT auto-accept on score alone.
    if dictionary.candidate_pool:
        keys = [cp[0] for cp in dictionary.candidate_pool]
        best_matches = process.extract(
            k_exact,
            keys,
            scorer=fuzz.token_sort_ratio,
            limit=3,
            score_cutoff=85.0,
        )
        if best_matches and ai_fallback:
            candidates: List[Dict[str, Any]] = []
            seen_sids = set()
            for matched_key, score, idx in best_matches:
                _, sid, tname, pind = dictionary.candidate_pool[idx]
                if sid not in seen_sids:
                    seen_sids.add(sid)
                    candidates.append({
                        "sponsor_id": sid,
                        "true_name": tname,
                        "primary_industry": pind,
                        "retrieval_score": score,
                    })

            verified = verify_candidate_match(
                raw_sponsor=raw_clean,
                candidates=candidates,
                context_text=content_text,
                title=title,
            )
            if verified and verified.get("sponsor_id"):
                conf = float(verified.get("confidence") or 0.90)
                return {
                    "resolved_sponsor_id": verified["sponsor_id"],
                    "normalized_sponsor": verified["true_name"],
                    "final_industry": verified["primary_industry"],
                    "confidence_score": round(conf, 2),
                    "review_flag": "No Review" if conf >= 0.85 else "Resolve",
                    "method": "Tier 3: Context-Grounded Verified Candidate Match",
                    "grounding_evidence": f"Context AI verified '{raw_clean}' -> '{verified['true_name']}': {verified.get('reasoning')}",
                }

    # Tier 4: Gemini 2.5 Flash Fallback for new/unresolved brands
    if ai_fallback:
        ai_res = classify_new_brand(raw_clean, context_text=content_text, title=title)
        if ai_res.get("primary_industry"):
            return {
                "resolved_sponsor_id": None,
                "normalized_sponsor": ai_res.get("brand_name") or raw_clean,
                "final_industry": ai_res.get("primary_industry"),
                "confidence_score": float(ai_res.get("confidence") or 0.85),
                "review_flag": "Resolve",
                "method": "Tier 4: Grounded AI New Entity",
                "grounding_evidence": ai_res.get("grounding_evidence"),
            }

    # Tier 5: Requires HITL Review
    return {
        "resolved_sponsor_id": None,
        "normalized_sponsor": raw_clean,
        "final_industry": None,
        "confidence_score": 0.0,
        "review_flag": "Resolve",
        "method": "Tier 5: Requires HITL Review",
        "grounding_evidence": "No dictionary match and AI fallback disabled or inconclusive",
    }


def classify_record(
    record: Dict[str, Any],
    dictionary: SponsorDictionary,
    url_sponsor_hints: Optional[Dict[str, List[str]]] = None,
    ai_fallback: bool = True,
    processed_at: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """
    Classifies a single sponsored content record into one or more industry_output items.
    Handles multiple sponsors, empty sponsors_raw resolution, and canonical URL cross-referencing.
    """
    ts = processed_at or datetime.now(timezone.utc)
    record_id = str(record.get("record_id") or "")
    title = str(record.get("title") or "")
    content_text = str(record.get("content_text") or "")
    content_url = str(record.get("content_url") or "")
    raw_sponsors = record.get("sponsors_raw") or []

    # Ensure raw_sponsors is list of strings
    if isinstance(raw_sponsors, str):
        raw_sponsors = [raw_sponsors]
    sponsors_to_classify = [str(s).strip() for s in raw_sponsors if str(s).strip()]

    # If raw_sponsors is empty, attempt recovery via canonical hints, resolved URLs, or AI
    if not sponsors_to_classify:
        # Check text for links and resolve shortlinks
        found_urls = re.findall(r"https?://\S+", content_text)
        resolved_urls = [resolve_shortlink(u) for u in found_urls]
        if content_url:
            resolved_urls.append(resolve_shortlink(content_url))

        # Check resolved URLs against URL sponsor hints
        if url_sponsor_hints:
            for r_url in resolved_urls:
                clean_r = r_url.split("?")[0].rstrip("/").lower().replace("www.", "")
                for hint_url, hint_sponsors in url_sponsor_hints.items():
                    clean_h = hint_url.split("?")[0].rstrip("/").lower().replace("www.", "")
                    if clean_r == clean_h or clean_r in clean_h or clean_h in clean_r:
                        sponsors_to_classify = list(hint_sponsors)
                        break
                if sponsors_to_classify:
                    break

        # Check known domain mappings from resolved URLs
        if not sponsors_to_classify:
            for r_url in resolved_urls:
                p_r = urllib.parse.urlsplit(r_url)
                host_r = p_r.netloc.lower()
                path_r = p_r.path.lower()
                if "pub.gov.sg" in host_r or "pubfloodalerts" in path_r:
                    sponsors_to_classify = ["PUB, Singapore's National Water Agency"]
                    break
                elif "scamshield.gov.sg" in host_r:
                    sponsors_to_classify = ["ScamShield"]
                    break
                elif "hpb.gov.sg" in host_r or "healthhub.sg" in host_r:
                    sponsors_to_classify = ["Health Promotion Board"]
                    break

        # Check publisher article landing pages for explicit disclosures
        if not sponsors_to_classify:
            for r_url in resolved_urls:
                p_r = urllib.parse.urlsplit(r_url)
                host_r = p_r.netloc.lower().replace("www.", "")
                if any(pub_dom in host_r for pub_dom in ["mothership.sg", "8days.sg", "cna.asia", "channelnewsasia.com", "straitstimes.com", "businesstimes.com.sg", "mustsharenews.com", "vulcanpost.com", "ricemedia.co", "asiaone.com"]):
                    if len(p_r.path.strip("/")) > 3:
                        try:
                            from bs4 import BeautifulSoup
                            from ingestion.sponsor_detection import detect_sponsorship
                            r_page = requests.get(r_url, timeout=4.0, headers={"User-Agent": "Mozilla/5.0"})
                            if r_page.status_code == 200:
                                s_page = BeautifulSoup(r_page.text, "html.parser")
                                page_text = " ".join([p.get_text() for p in s_page.find_all("p")])
                                is_sp, sps, _, _ = detect_sponsorship(page_text, url=r_url)
                                if sps:
                                    sponsors_to_classify = sps
                                    break
                        except Exception:
                            pass

        # Fallback to AI missing sponsor recovery
        if not sponsors_to_classify and ai_fallback:
            # Pass resolved URLs into recovery context
            ctx_text = content_text
            if resolved_urls:
                ctx_text = f"{content_text}\nResolved Links:\n" + "\n".join(resolved_urls)
            recovered = recover_missing_sponsor(title, ctx_text, content_url)
            sponsors_to_classify = [r["sponsor_name"] for r in recovered if r.get("sponsor_name")]

    # If still empty, return single unresolved record
    if not sponsors_to_classify:
        return [
            {
                "output_id": str(uuid.uuid4()),
                "record_id": record_id,
                "resolved_sponsor_id": None,
                "normalized_sponsor": None,
                "final_industry": None,
                "confidence_score": 0.0,
                "review_flag": "Resolve",
                "method": "Missing Disclosure (No Identifiable Sponsor)",
                "processed_at": ts,
            }
        ]

    outputs = []
    for sp_name in sponsors_to_classify:
        res = classify_sponsor(
            raw_sponsor=sp_name,
            dictionary=dictionary,
            title=title,
            content_text=content_text,
            ai_fallback=ai_fallback,
        )
        outputs.append(
            {
                "output_id": str(uuid.uuid4()),
                "record_id": record_id,
                "resolved_sponsor_id": res.get("resolved_sponsor_id"),
                "normalized_sponsor": res.get("normalized_sponsor"),
                "final_industry": res.get("final_industry"),
                "confidence_score": res.get("confidence_score", 0.0),
                "review_flag": res.get("review_flag", "Resolve"),
                "method": res.get("method"),
                "processed_at": ts,
            }
        )
    return outputs


def classify_records(
    records: List[Dict[str, Any]],
    dictionary: SponsorDictionary,
    url_sponsor_hints: Optional[Dict[str, List[str]]] = None,
    ai_fallback: bool = True,
    processed_at: Optional[datetime] = None,
) -> pd.DataFrame:
    """Classifies a list of records and returns an industry_output DataFrame."""
    all_outputs = []
    for rec in records:
        outs = classify_record(
            rec,
            dictionary=dictionary,
            url_sponsor_hints=url_sponsor_hints,
            ai_fallback=ai_fallback,
            processed_at=processed_at,
        )
        all_outputs.extend(outs)

    columns = [
        "output_id",
        "record_id",
        "resolved_sponsor_id",
        "normalized_sponsor",
        "final_industry",
        "confidence_score",
        "review_flag",
        "method",
        "processed_at",
    ]
    return pd.DataFrame(all_outputs, columns=columns)
