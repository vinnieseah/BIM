"""Unit tests for dictionary matching, candidate stripping, and fuzzy classification."""
from __future__ import annotations

import pandas as pd
import pytest
from pipeline.classifier.classify import (
    SponsorDictionary,
    clean_safe_exact,
    classify_sponsor,
    load_dictionary,
    strip_corp_and_country,
)


@pytest.fixture
def mock_dictionary() -> SponsorDictionary:
    df = pd.DataFrame([
        {
            "sponsor_id": "sp_dbs",
            "true_name": "DBS Bank",
            "primary_industry": "Financial Services (Banking, Insurance, FinTech)",
            "aliases": ["DBS", "POSB", "DBS Singapore"],
            "combined_name_pool": ["DBS Bank", "DBS", "POSB"],
        },
        {
            "sponsor_id": "sp_grab",
            "true_name": "Grab",
            "primary_industry": "Technology & Telecommunications",
            "aliases": ["Grab Singapore", "GrabMart", "GrabFood"],
            "combined_name_pool": ["Grab", "Grab Singapore"],
        },
        {
            "sponsor_id": "sp_starbucks",
            "true_name": "Starbucks",
            "primary_industry": "Food & Beverage",
            "aliases": ["Starbucks Coffee", "Starbucks Singapore"],
            "combined_name_pool": ["Starbucks", "Starbucks Coffee"],
        },
    ])
    return load_dictionary(df)


def test_clean_safe_exact():
    assert clean_safe_exact("  Starbucks Singapore!  ") == "starbucks singapore"
    assert clean_safe_exact("GrabMart / GrabFood") == "grabmart grabfood"


def test_strip_corp_and_country():
    assert strip_corp_and_country("DBS Bank Pte Ltd") == "dbs bank"
    assert strip_corp_and_country("Starbucks Coffee Singapore") == "starbucks coffee"


def test_tier_1_exact_match(mock_dictionary):
    res = classify_sponsor("DBS Bank", mock_dictionary, ai_fallback=False)
    assert res["normalized_sponsor"] == "DBS Bank"
    assert res["final_industry"] == "Financial Services (Banking, Insurance, FinTech)"
    assert res["confidence_score"] == 1.0
    assert "Tier 1" in res["method"]


def test_tier_1_alias_match(mock_dictionary):
    res = classify_sponsor("POSB", mock_dictionary, ai_fallback=False)
    assert res["normalized_sponsor"] == "DBS Bank"
    assert res["confidence_score"] == 1.0
    assert "Tier 1" in res["method"]


def test_tier_2_stripped_match(mock_dictionary):
    res = classify_sponsor("Starbucks Coffee Pte Ltd", mock_dictionary, ai_fallback=False)
    assert res["normalized_sponsor"] == "Starbucks"
    assert res["confidence_score"] >= 0.90
    assert "Tier 2" in res["method"]


def test_unresolved_sponsor_routes_to_review(mock_dictionary):
    res = classify_sponsor("Unknown Mysterious Startup", mock_dictionary, ai_fallback=False)
    assert res["review_flag"] == "Resolve"
    assert res["confidence_score"] < 0.85


def test_fuzzy_candidate_without_ai_does_not_auto_accept(mock_dictionary):
    # "Starbucks Coff" has fuzzy similarity >= 85 with "Starbucks Coffee",
    # but without AI verification, it must NOT auto-accept.
    res = classify_sponsor("Starbucks Coff", mock_dictionary, ai_fallback=False)
    assert res["review_flag"] == "Resolve"
    assert "Tier 5" in res["method"]


def test_fuzzy_candidate_with_ai_verification(mock_dictionary, monkeypatch):
    def mock_verify(*args, **kwargs):
        return {
            "sponsor_id": "sp_starbucks",
            "true_name": "Starbucks",
            "primary_industry": "Food & Beverage",
            "confidence": 0.92,
            "reasoning": "Context confirms Starbucks Coffee shop promotional deal.",
        }

    monkeypatch.setattr("pipeline.classifier.classify.verify_candidate_match", mock_verify)
    res = classify_sponsor(
        "Starbucks Coff",
        mock_dictionary,
        title="1-for-1 beverage at Starbucks Coff",
        content_text="Visit any store for promotion",
        ai_fallback=True,
    )
    assert res["resolved_sponsor_id"] == "sp_starbucks"
    assert res["normalized_sponsor"] == "Starbucks"
    assert res["final_industry"] == "Food & Beverage"
    assert res["review_flag"] == "No Review"
    assert "Tier 3" in res["method"]


def test_canonical_publisher_normalization():
    from pipeline.config import normalize_publisher
    assert normalize_publisher("mothershipsg") == "Mothership"
    assert normalize_publisher("BizTimes") == "The Business Times"
    assert normalize_publisher("the straits times") == "The Straits Times"
    assert normalize_publisher("asiaonecom") == "AsiaOne"
    assert normalize_publisher("vulcanpost") == "Vulcan Post"
    assert normalize_publisher("eight_days") == "8days"
    assert normalize_publisher("cna_news") == "CNA"
    assert normalize_publisher("unknown_third_party_blog") is None


def test_campaign_and_package_clustering():
    from pipeline.classifier.campaigns import cluster_campaigns_and_packages
    recs = [
        # DBS campaign flight: 2 placements sharing title keywords "millionaire" and "lucky draw"
        {
            "record_id": "rec_1",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "Stand to win DBS Millionaire Lucky Draw this December",
            "published_at": "2026-12-15T10:00:00Z",
            "sponsors_raw": ["DBS Bank"],
            "content_url": "https://mothership.sg/dbs-millionaire",
        },
        {
            "record_id": "rec_2",
            "publisher": "Mothership",
            "source_platform": ["telegram"],
            "title": "[Ad] DBS Millionaire Lucky Draw gives away $100,000",
            "published_at": "2026-12-16T12:00:00Z",
            "sponsors_raw": ["DBS Bank"],
            "content_url": "https://t.me/mothershipsg/500",
        },
        # Unrelated standalone DBS placement with different topic
        {
            "record_id": "rec_3",
            "publisher": "AsiaOne",
            "source_platform": ["website"],
            "title": "DBS digital transformation expands in regional markets",
            "published_at": "2026-12-20T14:00:00Z",
            "sponsors_raw": ["DBS Bank"],
            "content_url": "https://asiaone.com/dbs-digital",
        },
    ]

    clustered = cluster_campaigns_and_packages(recs)
    r1 = next(r for r in clustered if r["record_id"] == "rec_1")
    r2 = next(r for r in clustered if r["record_id"] == "rec_2")
    r3 = next(r for r in clustered if r["record_id"] == "rec_3")

    # rec_1 and rec_2 share campaign evidence and publisher Mothership
    assert r1["campaign_id"] is not None
    assert r1["campaign_id"] == r2["campaign_id"]
    assert r1["package_id"] is not None
    assert r1["package_id"] == r2["package_id"]

    # rec_3 has no common campaign evidence -> standalone
    assert r3["campaign_id"] is None
    assert r3["package_id"] is None


def test_package_clustering_strict_72h_constraint():
    from pipeline.classifier.campaigns import cluster_campaigns_and_packages
    recs = [
        {
            "record_id": "p_early",
            "publisher": "Mothership",
            "title": "Mega Carnival Bonanza across Singapore malls",
            "published_at": "2026-10-01T10:00:00Z",
            "sponsors_raw": ["CapitaLand"],
            "content_url": "https://mothership.sg/megasale-1",
        },
        {
            "record_id": "p_within_72h",
            "publisher": "Mothership",
            "title": "Mega Carnival Bonanza second announcement",
            "published_at": "2026-10-03T10:00:00Z", # 48 hours later (<= 72h)
            "sponsors_raw": ["CapitaLand"],
            "content_url": "https://mothership.sg/megasale-2",
        },
        {
            "record_id": "p_after_72h",
            "publisher": "Mothership",
            "title": "Mega Carnival Bonanza late wrapup",
            "published_at": "2026-10-06T12:00:00Z", # 122 hours later (> 72h from p_early, 74h from p_within)
            "sponsors_raw": ["CapitaLand"],
            "content_url": "https://mothership.sg/megasale-3",
        },
    ]

    clustered = cluster_campaigns_and_packages(recs)
    p1 = next(r for r in clustered if r["record_id"] == "p_early")
    p2 = next(r for r in clustered if r["record_id"] == "p_within_72h")
    p3 = next(r for r in clustered if r["record_id"] == "p_after_72h")

    # p1 and p2 should share campaign and package (48h span)
    assert p1["campaign_id"] is not None
    assert p1["campaign_id"] == p2["campaign_id"]
    assert p1["package_id"] is not None
    assert p1["package_id"] == p2["package_id"]

    # p3 shares campaign (within 14-day window) but exceeds 72h from p1, and alone in its window -> package_id must be None!
    assert p3["campaign_id"] == p1["campaign_id"]
    assert p3["package_id"] is None



def test_multi_sponsor_independent_classification(mock_dictionary):
    from pipeline.classifier.classify import classify_record
    record = {
        "record_id": "rec_multi_1",
        "publisher": "AsiaOne",
        "title": "Grab and DBS team up for cashback festival",
        "content_text": "Enjoy great discounts when paying with DBS on GrabFood",
        "content_url": "https://asiaone.com/grab-dbs-promo",
        "sponsors_raw": ["Grab Singapore", "DBS Bank"],
    }
    outputs = classify_record(record, mock_dictionary, ai_fallback=False)
    assert len(outputs) == 2
    out_grab = next(o for o in outputs if o["normalized_sponsor"] == "Grab")
    out_dbs = next(o for o in outputs if o["normalized_sponsor"] == "DBS Bank")

    assert out_grab["resolved_sponsor_id"] == "sp_grab"
    assert out_grab["final_industry"] == "Technology & Telecommunications"
    assert out_grab["confidence_score"] == 1.0

    assert out_dbs["resolved_sponsor_id"] == "sp_dbs"
    assert out_dbs["final_industry"] == "Financial Services (Banking, Insurance, FinTech)"
    assert out_dbs["confidence_score"] == 1.0


def test_auto_learning_7_safety_criteria(mock_dictionary):
    from pipeline.classifier.classify import check_auto_learning_safety

    # Safe commercial sponsor
    safe, msg = check_auto_learning_safety("Shopee Singapore", "Retail & E-Commerce", 0.95, mock_dictionary)
    assert safe is True

    # Criterion 1: Low confidence (< 0.90) fails
    safe, msg = check_auto_learning_safety("Shopee Singapore", "Retail & E-Commerce", 0.85, mock_dictionary)
    assert safe is False
    assert "below auto-learn threshold" in msg

    # Criterion 2: Publisher brand fails
    safe, msg = check_auto_learning_safety("Mothership", "Entertainment, Media & Gaming", 0.99, mock_dictionary)
    assert safe is False
    assert "publisher/editorial blacklist" in msg

    # Criterion 3: Generic descriptor fails
    safe, msg = check_auto_learning_safety("Government Partner", "Government & Public Sector", 0.95, mock_dictionary)
    assert safe is False
    assert "generic descriptor" in msg

    # Criterion 4: Invalid/empty name fails
    safe, msg = check_auto_learning_safety("12345", "Retail & E-Commerce", 0.95, mock_dictionary)
    assert safe is False
    assert "lacks valid alphanumeric content" in msg

    # Criterion 5: Collision with existing dictionary key fails
    safe, msg = check_auto_learning_safety("DBS", "Financial Services (Banking, Insurance, FinTech)", 0.95, mock_dictionary)
    assert safe is False
    assert "collides" in msg

    # Criterion 6: Invalid canonical industry fails
    safe, msg = check_auto_learning_safety("Valid Brand", "Non-Existent Industry", 0.95, mock_dictionary)
    assert safe is False
    assert "not in CANONICAL_INDUSTRIES" in msg


def test_stage_3_grounded_gemini_actions(mock_dictionary, monkeypatch):
    # Mock verify_sponsor_with_gemini returning MATCH_EXISTING
    def mock_gemini_match(*args, **kwargs):
        return {
            "action": "MATCH_EXISTING",
            "matched_sponsor_id": "sp_dbs",
            "canonical_brand_name": "DBS Bank",
            "primary_industry": "Financial Services (Banking, Insurance, FinTech)",
            "confidence": 0.92,
            "reasoning": "Unlisted alias DBS SG matches DBS Bank",
        }

    monkeypatch.setattr("pipeline.classifier.classify.verify_sponsor_with_gemini", mock_gemini_match)
    res = classify_sponsor("DBS SG Unlisted", mock_dictionary, ai_fallback=True)
    assert res["resolved_sponsor_id"] == "sp_dbs"
    assert res["normalized_sponsor"] == "DBS Bank"
    assert "Stage 3: Grounded Match" in res["method"]
    assert res["confidence_score"] == 0.92

    # Mock verify_sponsor_with_gemini returning REVIEW
    def mock_gemini_review(*args, **kwargs):
        return {
            "action": "REVIEW",
            "matched_sponsor_id": None,
            "canonical_brand_name": "Ambiguous Brand",
            "primary_industry": None,
            "confidence": 0.50,
            "reasoning": "Inconclusive promotional context",
        }

    monkeypatch.setattr("pipeline.classifier.classify.verify_sponsor_with_gemini", mock_gemini_review)
    res_rev = classify_sponsor("Ambiguous Brand", mock_dictionary, ai_fallback=True)
    assert res_rev["resolved_sponsor_id"] is None
    assert res_rev["review_flag"] == "Resolve"


def test_multi_sponsor_campaign_and_package_clustering():
    from pipeline.classifier.campaigns import cluster_campaigns_and_packages
    recs = [
        # Multi-sponsor placement rec_m1 containing Grab and DBS
        {
            "record_id": "rec_m1",
            "output_id": "out_grab_1",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "GrabFood Year-End Feast with DBS cards discount",
            "published_at": "2026-12-10T10:00:00Z",
            "resolved_sponsor": "Grab",
            "content_url": "https://mothership.sg/grab-dbs-feast",
        },
        {
            "record_id": "rec_m1",
            "output_id": "out_dbs_1",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "GrabFood Year-End Feast with DBS cards discount",
            "published_at": "2026-12-10T10:00:00Z",
            "resolved_sponsor": "DBS Bank",
            "content_url": "https://mothership.sg/grab-dbs-feast",
        },
        # Second Grab placement sharing "Year-End Feast" campaign evidence
        {
            "record_id": "rec_g2",
            "output_id": "out_grab_2",
            "publisher": "Mothership",
            "source_platform": ["telegram"],
            "title": "[Ad] GrabFood Year-End Feast deals up to 50% off",
            "published_at": "2026-12-12T12:00:00Z",
            "resolved_sponsor": "Grab",
            "content_url": "https://t.me/mothershipsg/555",
        },
    ]

    clustered = cluster_campaigns_and_packages(recs)
    m1_grab = next(r for r in clustered if r["output_id"] == "out_grab_1")
    m1_dbs = next(r for r in clustered if r["output_id"] == "out_dbs_1")
    g2_grab = next(r for r in clustered if r["output_id"] == "out_grab_2")

    # Grab items cluster together
    assert m1_grab["campaign_id"] is not None
    assert m1_grab["campaign_id"] == g2_grab["campaign_id"]
    assert m1_grab["package_id"] == g2_grab["package_id"]

    # DBS item in rec_m1 is standalone because DBS has no other placement with this campaign
    assert m1_dbs["campaign_id"] is None
    assert m1_dbs["package_id"] is None


