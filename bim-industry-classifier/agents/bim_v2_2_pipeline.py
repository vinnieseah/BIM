"""BIM V2.2 Production Classification Pipeline Helpers."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from agents.bim_v2_2_engine import BIMV22Matcher, clean_safe_exact, strip_corp_and_country
from agents.input_adapters import INDUSTRY_OUTPUT_COLUMNS


def _enforce_authoritative_industry(matcher: BIMV22Matcher, res: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Ensures known resolved sponsors ALWAYS take canonical name and primary_industry from the dictionary."""
    sid = res.get("resolved_sponsor_id")
    if sid and sid in matcher.sponsors:
        sp = matcher.sponsors[sid]
        return sp["true_name"], sp["primary_industry"]
    return res.get("normalized_sponsor"), res.get("final_industry")


def _extract_cta_url(content_text: str) -> str:
    urls = re.findall(r"https?://\S+", str(content_text or ""))
    return urls[-1].rstrip(".,;)") if urls else ""


def compute_review_group_key(
    row: Dict[str, Any],
    content_meta: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Computes an analyst grouping key for unresolved review rows while guarding
    against collapsing short/ambiguous tokens without matching context.
    Returns (group_key, group_type).
    """
    if row.get("review_flag") == "No Review":
        return None, None

    status = str(row.get("_status") or "")
    norm = str(row.get("normalized_sponsor") or "").strip()
    raw = str(row.get("_raw_sponsor") or "").strip()
    meta = content_meta or {}

    if status in ("missing_disclosure", "missing_unidentifiable", "insufficient_evidence", "not_sponsored"):
        cta = _extract_cta_url(meta.get("content_text") or "")
        title_k = clean_safe_exact(str(meta.get("title") or "")[:90])
        if cta:
            return f"missing_cta::{cta}", "campaign_cta"
        if title_k:
            return f"missing_title::{title_k}", "campaign_title"
        return f"missing_record::{row.get('record_id')}", "single_missing"

    label = norm or raw
    # Quarantined short/ambiguous brands stay record-scoped unless title+context explicitly align
    if status == "quarantined":
        return f"quarantined::{clean_safe_exact(raw)}::{row.get('record_id')}", "quarantined_ambiguous"

    core = strip_corp_and_country(label) or clean_safe_exact(label)
    if len(core) < 4:
        return f"short::{core}::{row.get('record_id')}", "ambiguous_short_name"
    return f"entity::{core}", "sponsor_identity"


def build_v2_2_industry_output(
    content_df: pd.DataFrame,
    matcher: BIMV22Matcher,
    processed_at: Optional[datetime] = None,
) -> pd.DataFrame:
    """
    Runs BIMV22Matcher.match_record() over raw BigQuery sponsors rows (`record_id`, `title`,
    `content_text`, `sponsors_raw`, optional `content_url`/`page_name`) and returns an
    `industry_output`-compatible DataFrame with analyst review grouping metadata.
    """
    ts = processed_at or datetime.now(timezone.utc)
    rows: List[Dict[str, Any]] = []
    meta_by_id: Dict[str, Dict[str, Any]] = {}

    for i, raw in content_df.iterrows():
        record_id = BIMV22Matcher._safe_str(raw.get("record_id")) or f"missing::{i}"
        title = BIMV22Matcher._safe_str(raw.get("title"))
        content_text = BIMV22Matcher._safe_str(raw.get("content_text"))
        content_url = BIMV22Matcher._safe_str(raw.get("content_url"))
        page_name = BIMV22Matcher._safe_str(raw.get("page_name"))
        publisher = BIMV22Matcher._safe_str(raw.get("publisher"))
        sponsors_raw = raw.get("sponsors_raw")
        meta_by_id[record_id] = {"title": title, "content_text": content_text, "content_url": content_url}

        matches = matcher.match_record(
            sponsors_raw=sponsors_raw,
            title=title,
            content_text=content_text,
            content_url=content_url,
            page_name=page_name,
            publisher=publisher,
        )
        for m in matches:
            norm_sponsor, final_ind = _enforce_authoritative_industry(matcher, m)
            sid = m.get("resolved_sponsor_id")
            review_flag = m.get("review_flag") or "Resolve"
            if not sid and review_flag == "No Review":
                review_flag = "Resolve"

            item = {
                "output_id": str(uuid.uuid4()),
                "record_id": record_id,
                "resolved_sponsor_id": sid,
                "normalized_sponsor": norm_sponsor,
                "final_industry": final_ind,
                "confidence_score": float(m.get("confidence_score") or 0.0),
                "review_flag": review_flag,
                "method": m.get("match_tier"),
                "processed_at": ts,
                "_raw_sponsor": m.get("raw_sponsor"),
                "_status": m.get("status"),
                "_grounding_evidence": m.get("grounding_evidence"),
            }
            gkey, gtype = compute_review_group_key(item, meta_by_id[record_id])
            item["_review_group_key"] = gkey
            item["_review_group_type"] = gtype
            rows.append(item)

    df = pd.DataFrame(
        rows,
        columns=INDUSTRY_OUTPUT_COLUMNS + ["_raw_sponsor", "_status", "_grounding_evidence", "_review_group_key", "_review_group_type"],
    )
    if not df.empty:
        counts = df.loc[df["_review_group_key"].notna(), "_review_group_key"].value_counts().to_dict()
        df["_review_group_size"] = df["_review_group_key"].map(lambda k: counts.get(k, 0) if pd.notna(k) else 0)
    else:
        df["_review_group_size"] = []
    return df


def run_v2_2_prelim_eval(
    prelim_df: pd.DataFrame,
    matcher: BIMV22Matcher,
    processed_at: Optional[datetime] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Runs BIMV22Matcher over an evaluation or Prelim DataFrame (`Extracted Sponsor`, `Topic`,
    optional `title`/`content_text`/`Record ID`) and returns (enriched_df, industry_output_df).
    """
    ts = processed_at or datetime.now(timezone.utc)
    enriched = prelim_df.copy()

    canon_names: List[Optional[str]] = []
    sponsor_ids: List[Optional[str]] = []
    industries: List[Optional[str]] = []
    confidences: List[float] = []
    sources: List[str] = []
    review_flags: List[str] = []
    out_rows: List[Dict[str, Any]] = []

    for i, row in enriched.iterrows():
        raw_sponsor = str(row.get("Extracted Sponsor") or "").strip()
        topic = str(row.get("Topic") or "").strip()
        title = str(row.get("title") or "").strip()
        content_text = str(row.get("content_text") or "").strip()
        content_url = str(row.get("URL") or row.get("content_url") or "").strip()
        eval_title = title or topic
        eval_content = content_text or topic

        m = matcher.match(raw_sponsor or None, title=eval_title, content_text=eval_content, content_url=content_url)
        norm_sponsor, final_ind = _enforce_authoritative_industry(matcher, m)
        sid = m.get("resolved_sponsor_id")
        rflag = m.get("review_flag") or "Resolve"
        if not sid and rflag == "No Review":
            rflag = "Resolve"

        canon_names.append(norm_sponsor)
        sponsor_ids.append(sid)
        industries.append(final_ind)
        confidences.append(float(m.get("confidence_score") or 0.0))
        sources.append(m.get("match_tier") or "")
        review_flags.append(rflag)

        record_id = str(row.get("Record ID") or row.get("record_id") or "").strip() or f"row::{i}"
        out_rows.append(
            {
                "output_id": str(uuid.uuid4()),
                "record_id": record_id,
                "resolved_sponsor_id": sid,
                "normalized_sponsor": norm_sponsor,
                "final_industry": final_ind,
                "confidence_score": float(m.get("confidence_score") or 0.0),
                "review_flag": rflag,
                "method": m.get("match_tier"),
                "processed_at": ts,
            }
        )

    enriched["Canonical Name"] = canon_names
    enriched["Sponsor ID"] = sponsor_ids
    enriched["Predicted Industry"] = industries
    enriched["Industry Confidence"] = confidences
    enriched["Industry Source"] = sources
    enriched["Review Flag"] = review_flags

    return enriched, pd.DataFrame(out_rows, columns=INDUSTRY_OUTPUT_COLUMNS)
