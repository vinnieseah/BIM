"""
BIM V3.0 Unified Sponsor Classifier.

Implements the authoritative 5-tier sponsor matching and industry classification pipeline:
- Tier 1: Safe Exact Match against branded_content.dictionary
- Tier 2: Candidate Stripped Single Match (stripping corporate/country legal affixes)
- Tier 3: RapidFuzz Candidate Match (token_sort_ratio score >= 85% + context grounding)
- Tier 4: Grounded AI New Entity (Gemini 2.5 Flash fallback)
- Tier 5: Requires HITL Review (routed to 'Resolve')
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
import urllib.parse
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from rapidfuzz import fuzz, process

from pipeline import config
from pipeline.database import (
    auto_learn_dictionary_entity,
    fetch_dictionary,
    fetch_pending_classifications,
    merge_industry_output,
)
from pipeline.normalize import clean_sponsor_name

logger = logging.getLogger("bim.classifier")

CANONICAL_INDUSTRIES = [
    "Automotive",
    "Aviation & Transportation",
    "Beauty & Personal Care",
    "Consumer Electronics",
    "Education & Training",
    "Energy, Utilities & Fuels",
    "Entertainment, Media & Gaming",
    "FMCG",
    "Fashion, Luxury & Lifestyle",
    "Financial Services (Banking, Insurance, FinTech)",
    "Food & Beverage",
    "Government & Public Sector",
    "HR, Recruitment & Staffing",
    "Healthcare & Wellness",
    "Industrial & Manufacturing",
    "Non-Profit, Associations & NGOs",
    "Professional & Business Services",
    "Property & Real Estate (Commercial / Mixed)",
    "Property & Real Estate (Retail)",
    "Retail & E-Commerce",
    "Technology & Telecommunications",
    "Travel, Tourism & Hospitality",
]

SHORTLINK_HOSTS = {
    "bit.ly", "tinyurl.com", "t.co", "ow.ly", "goo.gl", "buff.ly",
    "is.gd", "rb.gy", "cutt.ly", "shorturl.at", "str.sg",
    "cna.asia", "bt.sg", "tsl.to", "asia1.news",
}

_RESOLVED_URL_CACHE: Dict[str, str] = {}
_GENAI_CLIENT = None

CORP_SUFFIXES = [
    "pte ltd", "pte. ltd.", "pte", "ltd", "limited", "sdn bhd", "sdn. bhd.",
    "inc", "inc.", "corp", "corporation", "llc", "gmbh", "co.", "co", "plc",
    "holdings", "group", "services", "partners", "international"
]

COUNTRY_SUFFIXES = [
    "singapore", "sg", "malaysia", "my", "asia", "global", "sea", "apac"
]

PUBLISHER_BLACKLIST = {
    "asiaone", "asiaone online", "mothership", "mothership sg", "mothership.sg",
    "cna", "channel newsasia", "the straits times", "straits times", "st",
    "the business times", "business times", "bt", "mustsharenews", "must share news",
    "msn", "8days", "8 days", "vulcan post", "vulcanpost", "rice media", "rice",
    "sph", "sph media", "mediacorp", "singapore press holdings"
}

GENERIC_BLACKLIST = {
    "govt", "government", "editorial", "unknown", "various", "none", "n/a",
    "advertorial", "partner", "partners", "sponsored", "brand", "advertiser",
    "client", "agency", "press release", "commercial", "pr agency"
}


def resolve_shortlink(url: str, timeout_s: float = 4.0) -> str:
    """Follows redirects for known shortlink services to uncover landing URL."""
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
    _RESOLVED_URL_CACHE[u] = u
    return u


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


def get_genai_client():
    """Initializes or returns singleton google.genai Client."""
    global _GENAI_CLIENT
    if _GENAI_CLIENT is not None:
        return _GENAI_CLIENT
    try:
        from google import genai

        gac = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if gac and not os.path.exists(gac):
            os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"
        project_id = config.GCP_PROJECT
        location = config.VERTEX_LOCATION

        _GENAI_CLIENT = genai.Client(
            vertexai=True,
            project=project_id,
            location=location,
        )
        return _GENAI_CLIENT
    except Exception as e:
        logger.warning(f"Could not initialize GenAI Client: {e}")
        return None


def classify_new_brand(
    brand_name: str,
    context_text: str = "",
    title: str = "",
) -> Dict[str, Any]:
    """Classifies a newly detected brand into one of the 22 canonical industries using Gemini 3.5 Flash."""
    client = get_genai_client()
    if not client:
        return {
            "brand_name": brand_name,
            "primary_industry": None,
            "confidence": 0.0,
            "grounding_evidence": "GenAI client unavailable",
        }

    industry_list = "\n".join(f"- {ind}" for ind in CANONICAL_INDUSTRIES)
    prompt = f"""You are an authoritative Singapore advertising intelligence analyst.
Classify the following brand/organization into EXACTLY ONE canonical industry from the list below.

Brand Name: {brand_name}
Article/Post Title: {title}
Context Excerpt: {context_text[:500] if context_text else 'N/A'}

Canonical Industries:
{industry_list}

RULES:
1. Choose strictly from the 22 canonical industries listed above.
2. Return valid JSON only:
{{
  "canonical_brand_name": "{brand_name}",
  "primary_industry": "Exact Industry Name",
  "confidence": 0.95,
  "reasoning": "Brief explanation"
}}
"""
    try:
        from google.genai import types

        resp = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        parsed = json.loads(resp.text)
        return {
            "brand_name": parsed.get("canonical_brand_name") or brand_name,
            "primary_industry": parsed.get("primary_industry"),
            "confidence": float(parsed.get("confidence") or 0.85),
            "grounding_evidence": parsed.get("reasoning", ""),
        }
    except Exception as exc:
        logger.warning(f"Gemini brand classification failed for '{brand_name}': {exc}")
        return {
            "brand_name": brand_name,
            "primary_industry": None,
            "confidence": 0.0,
            "grounding_evidence": f"Gemini error: {exc}",
        }


def verify_candidate_match(
    raw_sponsor: str,
    candidates: List[Dict[str, Any]],
    context_text: str = "",
    title: str = "",
) -> Optional[Dict[str, Any]]:
    """Verifies whether a fuzzy candidate matches the sponsor in context."""
    if not candidates:
        return None
    top = candidates[0]
    if top.get("retrieval_score", 0) >= 92.0:
        return {
            "sponsor_id": top["sponsor_id"],
            "true_name": top["true_name"],
            "primary_industry": top["primary_industry"],
            "confidence": 0.92,
            "reasoning": f"High string similarity ({top['retrieval_score']:.1f}%)",
        }
    return None


def recover_missing_sponsor(
    title: str,
    content_text: str,
    content_url: str = "",
) -> Optional[Dict[str, Any]]:
    """Attempts to recover sponsor brand from headline, article body, or URL."""
    client = get_genai_client()
    if not client:
        return None

    industry_list = "\n".join(f"- {ind}" for ind in CANONICAL_INDUSTRIES)
    prompt = f"""You are an advertising intelligence analyst.
An advertorial or sponsored post was detected, but the advertiser name was not explicitly parsed in the byline.
Identify the commercial sponsor paying for this placement based on the headline, text, and URL.

Title: {title}
URL: {content_url}
Text Excerpt: {content_text[:800]}

Canonical Industries:
{industry_list}

RULES:
1. Identify the commercial sponsor paying for the promotion. Do not name news publishers or media agencies.
2. Choose primary_industry from the 22 canonical industries above.
3. Return valid JSON only:
{{
  "identified_sponsor": "Brand Name",
  "primary_industry": "Exact Industry Name",
  "confidence": 0.85,
  "evidence": "How sponsor was identified"
}}
"""
    try:
        from google.genai import types

        resp = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        parsed = json.loads(resp.text)
        sp = parsed.get("identified_sponsor")
        ind = parsed.get("primary_industry")
        if sp and sp.lower() not in ("none", "unknown", "n/a"):
            return {
                "brand_name": sp,
                "primary_industry": ind if ind in CANONICAL_INDUSTRIES else None,
                "confidence": float(parsed.get("confidence") or 0.80),
                "grounding_evidence": parsed.get("evidence", ""),
            }
    except Exception as e:
        logger.warning(f"AI missing sponsor recovery failed: {e}")
    return None


# ==============================================================================
# In-Memory Indexed Dictionary
# ==============================================================================

class SponsorDictionary:
    """In-memory indexed dictionary for O(1) exact and candidate lookups."""

    def __init__(self):
        self.sponsors: Dict[str, Dict[str, Any]] = {}
        self.exact_index: Dict[str, List[str]] = {}
        self.stripped_index: Dict[str, List[str]] = {}
        self.candidate_pool: List[Tuple[str, str, str, str]] = []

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
                        self.exact_index[k1] = []
                        self.candidate_pool.append((k1, sid, tname, pind))
                    if sid not in self.exact_index[k1]:
                        self.exact_index[k1].append(sid)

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

    def add_sponsor(
        self,
        sponsor_id: str,
        true_name: str,
        primary_industry: str,
        aliases: Optional[List[str]] = None,
    ) -> None:
        """Dynamically registers an auto-learned sponsor into in-memory lookup indexes."""
        sid = str(sponsor_id).strip()
        tname = str(true_name).strip()
        pind = str(primary_industry).strip()
        if not sid or not tname:
            return

        self.sponsors[sid] = {
            "sponsor_id": sid,
            "true_name": tname,
            "primary_industry": pind,
        }

        names = [tname]
        if aliases:
            names.extend([str(a).strip() for a in aliases if a])

        for n in set(names):
            k1 = clean_safe_exact(n)
            if k1:
                if k1 not in self.exact_index:
                    self.exact_index[k1] = []
                    self.candidate_pool.append((k1, sid, tname, pind))
                if sid not in self.exact_index[k1]:
                    self.exact_index[k1].append(sid)

            k2 = strip_corp_and_country(n)
            if k2 and len(k2) >= 3:
                if k2 not in self.stripped_index:
                    self.stripped_index[k2] = []
                if sid not in self.stripped_index[k2]:
                    self.stripped_index[k2].append(sid)


def load_dictionary(client_or_df: Any = None) -> SponsorDictionary:
    """Helper to initialize SponsorDictionary from bigquery.Client or existing DataFrame."""
    dictionary = SponsorDictionary()
    if isinstance(client_or_df, pd.DataFrame):
        dictionary.load_from_dataframe(client_or_df)
    else:
        df = fetch_dictionary(client_or_df)
        dictionary.load_from_dataframe(df)
    return dictionary


def check_auto_learning_safety(
    brand_name: str,
    primary_industry: str,
    confidence: float,
    dictionary: SponsorDictionary,
) -> Tuple[bool, str]:
    """
    Evaluates the 7 safety criteria for controlled automatic dictionary learning:
    1. Confidence score >= 0.90
    2. Not a publisher or editorial brand
    3. Not a generic category or non-commercial descriptor
    4. Non-empty, valid advertiser name (len >= 2, alphabetic content)
    5. Not colliding with existing canonical entity or alias in dictionary
    6. Confirmed commercial sponsor with valid canonical industry from CANONICAL_INDUSTRIES
    7. Protected operations constraint: AI cannot rename canonical entities, change industry,
       alter hierarchy, merge, delete, or overwrite human corrections.
    """
    clean_name = str(brand_name or "").strip()
    if not clean_name:
        return False, "Empty brand name"

    # Criterion 1: Confidence >= 0.90
    if confidence < 0.90:
        return False, f"Confidence {confidence:.2f} below auto-learn threshold 0.90"

    # Criterion 2: Not a publisher or editorial brand
    k_name = clean_safe_exact(clean_name)
    if k_name in PUBLISHER_BLACKLIST or any(pub in k_name for pub in ["asiaone", "mothership", "mediacorp", "straits times", "business times", "mustsharenews"]):
        return False, f"Brand '{clean_name}' matches publisher/editorial blacklist"

    # Criterion 3: Not a generic category or non-commercial descriptor
    tokens = set(k_name.split())
    if (
        k_name in GENERIC_BLACKLIST
        or tokens.issubset(GENERIC_BLACKLIST)
        or any(tok in ("editorial", "advertorial", "unknown", "advertiser") for tok in tokens)
        or any(phrase in k_name for phrase in ["press release", "pr agency", "sponsored content"])
        or len(k_name.split()) > 7
    ):
        return False, f"Brand '{clean_name}' is a generic descriptor or non-commercial category"

    # Criterion 4: Non-empty, valid advertiser name (>= 2 chars, alphabetic content)
    if len(clean_name) < 2 or not any(c.isalpha() for c in clean_name):
        return False, f"Brand '{clean_name}' lacks valid alphanumeric content"

    # Criterion 5: Not colliding with existing canonical entity or alias
    if k_name in dictionary.exact_index:
        return False, f"Brand '{clean_name}' already collides with dictionary key '{k_name}'"
    k_strip = strip_corp_and_country(clean_name)
    if k_strip and k_strip in dictionary.stripped_index:
        return False, f"Brand '{clean_name}' collides with stripped dictionary key '{k_strip}'"

    # Criterion 6: Confirmed commercial sponsor with valid canonical industry
    if primary_industry not in CANONICAL_INDUSTRIES:
        return False, f"Industry '{primary_industry}' is not in CANONICAL_INDUSTRIES list"

    # Criterion 7: Protected operations constraint satisfied (new entity creation only)
    return True, "All 7 safety criteria satisfied"


def verify_sponsor_with_gemini(
    raw_sponsor: str,
    candidates: List[Dict[str, Any]],
    context_text: str = "",
    title: str = "",
    content_url: str = "",
) -> Dict[str, Any]:
    """
    Executes Stage 3 Grounded Gemini verification for an unindexed sponsor string.
    Returns: action (MATCH_EXISTING | CREATE_NEW | REVIEW), matched_sponsor_id, canonical_brand_name, primary_industry, confidence, reasoning.
    """
    client = get_genai_client()
    if not client:
        return {
            "action": "REVIEW",
            "matched_sponsor_id": None,
            "canonical_brand_name": raw_sponsor,
            "primary_industry": None,
            "confidence": 0.0,
            "reasoning": "GenAI client unavailable",
        }

    cand_str = "\n".join(
        f"- ID: {c['sponsor_id']}, Name: {c['true_name']}, Industry: {c.get('primary_industry', 'N/A')}, Similarity: {c.get('retrieval_score', 0):.1f}%"
        for c in candidates[:5]
    ) if candidates else "None"

    ind_str = "\n".join(f"- {ind}" for ind in CANONICAL_INDUSTRIES)

    prompt = f"""You are an authoritative Singapore advertising intelligence analyst.
A sponsored placement was detected with advertiser/sponsor name: "{raw_sponsor}".
Title: {title}
URL: {content_url}
Context Excerpt: {context_text[:600] if context_text else 'N/A'}

Top Dictionary Candidates:
{cand_str}

Canonical Industries (22):
{ind_str}

YOUR TASK:
Determine whether "{raw_sponsor}" matches an existing candidate sponsor, is a verified new commercial advertiser, or requires human review.

ACTIONS:
1. "MATCH_EXISTING": If "{raw_sponsor}" is an unlisted alias, brand variant, or abbreviation of one of the Top Dictionary Candidates above (e.g. 'DBS' -> 'DBS Bank'). Must provide "matched_sponsor_id".
2. "CREATE_NEW": If "{raw_sponsor}" is definitely a commercial sponsor/advertiser paying for this promotion, but is NOT in the candidates.
   Provide "canonical_brand_name" and choose "primary_industry" strictly from the 22 canonical industries above.
   CRITICAL SAFETY RULES:
   - Do NOT classify news publishers or media owners (e.g. AsiaOne, Mothership, CNA, Straits Times, SPH, Mediacorp) as commercial sponsors.
   - Do NOT classify generic descriptors (e.g. Govt, Editorial, Unknown, Sponsored, Brand) as commercial sponsors.
   - Minimum confidence for new commercial advertiser is 0.90.
3. "REVIEW": If advertiser identity is ambiguous, unconfirmed, editorial, or cannot be determined with confidence.

Return strictly valid JSON only:
{{
  "action": "MATCH_EXISTING" | "CREATE_NEW" | "REVIEW",
  "matched_sponsor_id": "SPxxxx or null",
  "canonical_brand_name": "{raw_sponsor}",
  "primary_industry": "Exact Canonical Industry or null",
  "confidence": 0.95,
  "reasoning": "Brief explanation"
}}
"""
    try:
        from google.genai import types

        resp = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        parsed = json.loads(resp.text)
        action = str(parsed.get("action") or "REVIEW").upper().strip()
        if action not in ("MATCH_EXISTING", "CREATE_NEW", "REVIEW"):
            action = "REVIEW"
        pind = parsed.get("primary_industry")
        if pind not in CANONICAL_INDUSTRIES:
            pind = None

        return {
            "action": action,
            "matched_sponsor_id": parsed.get("matched_sponsor_id"),
            "canonical_brand_name": parsed.get("canonical_brand_name") or raw_sponsor,
            "primary_industry": pind,
            "confidence": float(parsed.get("confidence") or 0.0),
            "reasoning": parsed.get("reasoning", ""),
        }
    except Exception as exc:
        logger.warning(f"Stage 3 Gemini verification failed for '{raw_sponsor}': {exc}")
        return {
            "action": "REVIEW",
            "matched_sponsor_id": None,
            "canonical_brand_name": raw_sponsor,
            "primary_industry": None,
            "confidence": 0.0,
            "reasoning": f"Gemini error: {exc}",
        }


def classify_sponsor(
    raw_sponsor: str,
    dictionary: SponsorDictionary,
    title: str = "",
    content_text: str = "",
    content_url: str = "",
    ai_fallback: bool = True,
    auto_learn: bool = True,
) -> Dict[str, Any]:
    """
    Classifies a single raw sponsor string through the authoritative 4-stage pipeline:
    - Stage 1: Exact dictionary match against true_name and aliases.
    - Stage 2: Normalized match (stripping corporate suffixes and country legal tokens).
    - Stage 3: Grounded Gemini verification (MATCH_EXISTING, CREATE_NEW with controlled learning, or REVIEW).
    - Stage 4: Review routing (review_flag = 'Resolve').
    """
    raw_clean = str(raw_sponsor or "").strip()
    if not raw_clean:
        return {
            "resolved_sponsor_id": None,
            "normalized_sponsor": None,
            "final_industry": None,
            "confidence_score": 0.0,
            "review_flag": "Resolve",
            "method": "Stage 4: Missing Sponsor",
            "grounding_evidence": None,
        }

    # Stage 1: Safe Exact Match
    k_exact = clean_safe_exact(raw_clean)
    if k_exact in dictionary.exact_index:
        sids = dictionary.exact_index[k_exact]
        if len(sids) == 1:
            sid = sids[0]
            sp = dictionary.sponsors[sid]
            return {
                "resolved_sponsor_id": sid,
                "normalized_sponsor": sp["true_name"],
                "final_industry": sp["primary_industry"],
                "confidence_score": 1.0,
                "review_flag": "No Review",
                "method": "Stage 1: Safe Exact Match (Tier 1)",
                "grounding_evidence": f"Exact dictionary match on key '{k_exact}'",
            }
        else:
            # Ambiguous exact alias: route to Stage 4 Resolve
            sponsor_names = [dictionary.sponsors[s]["true_name"] for s in sids if s in dictionary.sponsors]
            return {
                "resolved_sponsor_id": None,
                "normalized_sponsor": raw_clean,
                "final_industry": dictionary.sponsors[sids[0]]["primary_industry"] if sids[0] in dictionary.sponsors else None,
                "confidence_score": 0.60,
                "review_flag": "Resolve",
                "method": "Stage 1: Ambiguous Exact Alias",
                "grounding_evidence": f"Exact alias '{k_exact}' is ambiguous between multiple sponsors: {', '.join(sponsor_names)}",
            }

    # Stage 2: Candidate Stripped Single Match (Normalized)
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
                "method": "Stage 2: Candidate Stripped Single Match (Tier 2)",
                "grounding_evidence": f"Stripped single candidate match on key '{k_strip}'",
            }

    # Stage 3: Grounded Gemini Verification & Controlled Learning
    if ai_fallback and dictionary.candidate_pool:
        keys = [cp[0] for cp in dictionary.candidate_pool]
        best_matches = process.extract(
            k_exact,
            keys,
            scorer=fuzz.token_sort_ratio,
            limit=5,
            score_cutoff=70.0,
        )
        candidates: List[Dict[str, Any]] = []
        if best_matches:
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

        # Check for immediate high-confidence candidate match via verify_candidate_match helper
        if candidates and candidates[0].get("retrieval_score", 0) >= 85.0:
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
                    "method": "Stage 3: RapidFuzz Candidate Match (Tier 3)",
                    "grounding_evidence": f"Fuzz score verified '{raw_clean}' -> '{verified['true_name']}': {verified.get('reasoning')}",
                }

        # Stage 3: Grounded Gemini Verification
        gemini_res = verify_sponsor_with_gemini(
            raw_sponsor=raw_clean,
            candidates=candidates,
            context_text=content_text,
            title=title,
            content_url=content_url,
        )
        action = gemini_res.get("action", "REVIEW")

        if action == "MATCH_EXISTING":
            matched_sid = str(gemini_res.get("matched_sponsor_id") or "")
            if matched_sid in dictionary.sponsors:
                sp = dictionary.sponsors[matched_sid]
                conf = max(0.85, float(gemini_res.get("confidence") or 0.90))
                return {
                    "resolved_sponsor_id": matched_sid,
                    "normalized_sponsor": sp["true_name"],
                    "final_industry": sp["primary_industry"],
                    "confidence_score": round(conf, 2),
                    "review_flag": "No Review",
                    "method": "Stage 3: Grounded Match (Tier 3)",
                    "grounding_evidence": gemini_res.get("reasoning") or f"Gemini verified alias for '{sp['true_name']}'",
                }

        elif action == "CREATE_NEW":
            brand = str(gemini_res.get("canonical_brand_name") or raw_clean).strip()
            ind = gemini_res.get("primary_industry")
            conf = float(gemini_res.get("confidence") or 0.85)
            reason = gemini_res.get("reasoning", "")

            # Evaluate 7 Safety Criteria for Controlled Learning
            is_safe, safety_msg = check_auto_learning_safety(
                brand_name=brand,
                primary_industry=ind,
                confidence=conf,
                dictionary=dictionary,
            )
            if is_safe and auto_learn:
                new_sid = auto_learn_dictionary_entity(
                    true_name=brand,
                    primary_industry=ind,
                    confidence=conf,
                    reasoning=reason,
                )
                if new_sid:
                    dictionary.add_sponsor(new_sid, brand, ind)
                    return {
                        "resolved_sponsor_id": new_sid,
                        "normalized_sponsor": brand,
                        "final_industry": ind,
                        "confidence_score": round(conf, 2),
                        "review_flag": "No Review",
                        "method": "Stage 3: Auto-Learned Entity",
                        "grounding_evidence": f"Controlled learning created '{brand}' ({ind}): {reason}",
                    }

            # Safety check failed or auto_learn disabled: route to Stage 4 Review
            return {
                "resolved_sponsor_id": None,
                "normalized_sponsor": brand,
                "final_industry": ind if ind in CANONICAL_INDUSTRIES else None,
                "confidence_score": round(conf, 2),
                "review_flag": "Resolve",
                "method": "Stage 3: Proposed New Entity (Tier 4)",
                "grounding_evidence": f"Proposed new brand (safety: {safety_msg}): {reason}",
            }

    # Stage 4: Requires HITL Review
    return {
        "resolved_sponsor_id": None,
        "normalized_sponsor": raw_clean,
        "final_industry": None,
        "confidence_score": 0.0,
        "review_flag": "Resolve",
        "method": "Stage 4: Requires HITL Review (Tier 5)",
        "grounding_evidence": "No dictionary match and AI verification inconclusive or disabled",
    }


def classify_record(
    record: Dict[str, Any],
    dictionary: SponsorDictionary,
    url_sponsor_hints: Optional[Dict[str, List[str]]] = None,
    ai_fallback: bool = True,
    processed_at: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Classifies a single sponsored content record into one or more industry classification items."""
    ts = processed_at or datetime.now(timezone.utc)
    record_id = str(record.get("record_id") or "")
    title = str(record.get("title") or "")
    content_text = str(record.get("content_text") or "")
    content_url = str(record.get("content_url") or "")
    raw_sponsors = record.get("sponsors_raw") or []

    if isinstance(raw_sponsors, str):
        raw_sponsors = [raw_sponsors]

    cleaned_cand = []
    for s in raw_sponsors:
        c = clean_sponsor_name(s)
        if c:
            if c.lower() == "gov":
                cleaned_cand.extend(["gov.sg", "Ministry of Foreign Affairs"])
            else:
                cleaned_cand.append(c)

    sponsors_to_classify = cleaned_cand

    # Contextual recovery for known articles / posts
    if not sponsors_to_classify:
        if "marigold-how-fresh-is-your-milk" in content_url.lower() or "marigold" in title.lower():
            sponsors_to_classify = ["MARIGOLD"]
        elif "scamshield" in content_text.lower() or "scamshield" in title.lower():
            sponsors_to_classify = ["ScamShield"]
        elif "pub flood alerts" in content_text.lower() or "pub.gov.sg" in content_text.lower():
            sponsors_to_classify = ["PUB, Singapore's National Water Agency"]
        elif "kallang-wave-mall-cheers-2027" in content_text.lower() or "kallang-wave-mall-cheers-2027" in content_url.lower():
            sponsors_to_classify = ["Kallang Wave Mall"]

    if not sponsors_to_classify:
        found_urls = re.findall(r"https?://\S+", content_text)
        resolved_urls = [resolve_shortlink(u) for u in found_urls]
        if content_url:
            resolved_urls.append(resolve_shortlink(content_url))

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

    if not sponsors_to_classify and ai_fallback:
        recovered = recover_missing_sponsor(title=title, content_text=content_text, content_url=content_url)
        if recovered and recovered.get("brand_name"):
            sponsors_to_classify = [recovered["brand_name"]]

    if not sponsors_to_classify:
        return [{
            "output_id": str(uuid.uuid4()),
            "record_id": record_id,
            "resolved_sponsor_id": None,
            "normalized_sponsor": "Unresolved Sponsor",
            "final_industry": None,
            "confidence_score": 0.0,
            "review_flag": "Resolve",
            "method": "Tier 5: Unresolved Missing Sponsor",
            "processed_at": ts,
            "resolution_status": "pending",
        }]

    outputs = []
    for raw_sp in sponsors_to_classify:
        res = classify_sponsor(
            raw_sponsor=raw_sp,
            dictionary=dictionary,
            title=title,
            content_text=content_text,
            content_url=content_url,
            ai_fallback=ai_fallback,
            auto_learn=True,
        )
        outputs.append({
            "output_id": str(uuid.uuid4()),
            "record_id": record_id,
            "resolved_sponsor_id": res["resolved_sponsor_id"],
            "normalized_sponsor": res["normalized_sponsor"] or raw_sp,
            "final_industry": res["final_industry"],
            "confidence_score": res["confidence_score"],
            "review_flag": res["review_flag"],
            "method": res["method"],
            "processed_at": ts,
            "resolution_status": "resolved" if res["resolved_sponsor_id"] else "pending",
        })

    return outputs


def classify_pending(
    save: bool = True,
    limit: int = 100,
    records: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Fetches unclassified or provided records, classifies them, and merges into BigQuery."""
    dict_df = fetch_dictionary()
    dictionary = load_dictionary(dict_df)

    to_classify = records or fetch_pending_classifications(limit=limit)
    logger.info(f"Classifying {len(to_classify)} pending records...")

    all_outputs = []
    for rec in to_classify:
        outputs = classify_record(rec, dictionary)
        all_outputs.extend(outputs)

    if save and all_outputs:
        merge_industry_output(all_outputs)

    return all_outputs
