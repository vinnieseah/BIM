"""
BIM V3.0 AI Classifier & Entity Resolution Fallback.
Provides Gemini 2.5 Flash brand entity classification and missing sponsor recovery.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger("bim_ai_classifier")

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

_GENAI_CLIENT = None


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
        project_id = os.environ.get("GCP_PROJECT", "asiaone-generative-ai")
        location = os.environ.get("VERTEX_LOCATION", "asia-southeast1")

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
    """
    Classifies a newly detected brand into one of the 22 canonical industries using Gemini 2.5 Flash.
    Returns: {
        'brand_name': str,
        'primary_industry': str,
        'confidence': float,
        'grounding_evidence': str
    }
    """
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
2. If the brand operates in Singapore/SE Asia (e.g. Magnolia is dairy/FMCG/F&B, ScamShield is Government/Anti-Scam, Linktree is Tech), assign its primary commercial sector.
3. Return valid JSON only:
{{
  "canonical_brand_name": "{brand_name}",
  "primary_industry": "Exact Industry Name",
  "confidence": 0.95,
  "reasoning": "Brief explanation"
}}
"""
    try:
        from google.genai import types

        model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        resp = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        text = resp.text or ""
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            data = json.loads(match.group(0))
            pind = data.get("primary_industry")
            if pind in CANONICAL_INDUSTRIES:
                return {
                    "brand_name": data.get("canonical_brand_name") or brand_name,
                    "primary_industry": pind,
                    "confidence": float(data.get("confidence") or 0.85),
                    "grounding_evidence": data.get("reasoning", "Gemini 2.5 Flash classification"),
                }
            # Fallback fuzzy match on industry if slight variant returned
            for cand in CANONICAL_INDUSTRIES:
                if cand.lower() == str(pind).lower():
                    return {
                        "brand_name": data.get("canonical_brand_name") or brand_name,
                        "primary_industry": cand,
                        "confidence": float(data.get("confidence") or 0.85),
                        "grounding_evidence": data.get("reasoning", "Gemini 2.5 Flash classification"),
                    }
    except Exception as e:
        logger.warning(f"Error in Gemini brand classification for '{brand_name}': {e}")

    return {
        "brand_name": brand_name,
        "primary_industry": None,
        "confidence": 0.0,
        "grounding_evidence": f"Classification failed: {e}",
    }


def verify_candidate_match(
    raw_sponsor: str,
    candidates: List[Dict[str, Any]],
    context_text: str = "",
    title: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Verifies whether a raw extracted sponsor corresponds to one of the retrieved dictionary candidates,
    grounded in the article/post context.
    Returns:
        {
            "sponsor_id": str,
            "true_name": str,
            "primary_industry": str,
            "confidence": float,
            "reasoning": str,
        }
        or None if no candidate matches or verification fails.
    """
    if not candidates:
        return None

    client = get_genai_client()
    if not client:
        return None

    candidate_lines = "\n".join(
        f"- ID: {c.get('sponsor_id')}, True Name: {c.get('true_name')}, Industry: {c.get('primary_industry')}"
        for c in candidates
    )

    prompt = f"""You are an authoritative Singapore advertising intelligence analyst.
A sponsor string was extracted from an article/post: "{raw_sponsor}"
Fuzzy retrieval from our verified sponsor dictionary returned the following potential candidate(s):
{candidate_lines}

Article/Post Title: {title}
Context Excerpt:
{context_text[:800] if context_text else 'N/A'}

TASK:
Determine if the extracted sponsor "{raw_sponsor}" is genuinely referring to one of the dictionary candidates based strictly on the article/post context.

RULES:
1. ONLY confirm a match if the article context confirms they are the exact same organization/brand (e.g. abbreviations, brand variants, colloquial names).
2. If "{raw_sponsor}" is a different company, an independent startup, or unrelated entity, return null for matched_sponsor_id.
3. NEVER invent or substitute an unlisted sponsor.
4. Return valid JSON only:
{{
  "matched_sponsor_id": "<sponsor_id from candidate list or null>",
  "confidence": 0.95,
  "reasoning": "Brief explanation of grounding"
}}
"""
    try:
        from google.genai import types

        model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        resp = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        text = resp.text or ""
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            data = json.loads(match.group(0))
            matched_id = data.get("matched_sponsor_id")
            if matched_id:
                for cand in candidates:
                    if cand.get("sponsor_id") == matched_id:
                        return {
                            "sponsor_id": cand["sponsor_id"],
                            "true_name": cand["true_name"],
                            "primary_industry": cand["primary_industry"],
                            "confidence": float(data.get("confidence") or 0.90),
                            "reasoning": data.get("reasoning", "Verified by context-grounded AI"),
                        }
    except Exception as e:
        logger.warning(f"Error verifying fuzzy candidate for '{raw_sponsor}': {e}")

    return None



def recover_missing_sponsor(
    title: str,
    content_text: str,
    content_url: str = "",
) -> List[Dict[str, Any]]:
    """
    Recovers missing sponsor disclosures from post copy or CTA metadata when raw_sponsors is empty.
    Returns list of {
        'sponsor_name': str,
        'confidence': float,
        'reasoning': str
    }
    """
    client = get_genai_client()
    if not client:
        return []

    excerpt = content_text[:1200] if content_text else ""
    prompt = f"""You are an advertising analyst for Singapore commercial media.
Analyze this post/article and extract the explicit commercial sponsor/brand name(s).

Title: {title}
URL: {content_url}
Content:
{excerpt}

RULES:
1. Extract sponsor names ONLY if clearly named in the text, title, sponsorship disclosure, or campaign call-to-action.
2. If this is government / public agency (e.g. PUB, ScamShield, NCPC, HPB, gov.sg), extract the agency name.
3. Return valid JSON only:
{{
  "sponsors": [
    {{
      "sponsor_name": "Official Brand / Agency Name",
      "confidence": 0.95,
      "reasoning": "Explicit sponsor stated in disclosure or campaign"
    }}
  ]
}}
"""
    try:
        from google.genai import types

        model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        resp = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        text = resp.text or ""
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            data = json.loads(match.group(0))
            return data.get("sponsors") or []
    except Exception as e:
        logger.warning(f"Error in Gemini missing sponsor recovery: {e}")

    return []
