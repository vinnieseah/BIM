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
        },
        {
            "sponsor_id": "sp_grab",
            "true_name": "Grab",
            "primary_industry": "Technology & Telecommunications",
            "aliases": ["Grab Singapore", "GrabMart", "GrabFood"],
        },
        {
            "sponsor_id": "sp_starbucks",
            "true_name": "Starbucks",
            "primary_industry": "Food & Beverage",
            "aliases": ["Starbucks Coffee", "Starbucks Singapore"],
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


def test_tier_2_guarded_fuzzy_match(mock_dictionary):
    # "Starbucks Coff" has fuzzy similarity 93.3% >= 92% with "Starbucks Coffee"
    res = classify_sponsor("Starbucks Coff", mock_dictionary, ai_fallback=False)
    assert res["normalized_sponsor"] == "Starbucks"
    assert res["confidence_score"] >= 0.92
    assert "Tier 2" in res["method"]
    assert res["review_flag"] == "No Review"


def test_fuzzy_candidate_without_ai_does_not_auto_accept(mock_dictionary):
    # "Starbucks Cafe" has fuzzy similarity 86.7% with "Starbucks Coffee" (< 92% threshold),
    # so without AI verification, it must NOT auto-accept and must route to Tier 4 review.
    res = classify_sponsor("Starbucks Cafe", mock_dictionary, ai_fallback=False)
    assert res["review_flag"] == "Resolve"
    assert "Tier 4" in res["method"]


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
        "Starbucks Cafe",
        mock_dictionary,
        title="1-for-1 beverage at Starbucks Cafe",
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


def test_campaign_flight_window_max_days_guard():
    from pipeline.classifier.campaigns import cluster_campaigns_and_packages
    # Three placements with same title and sponsor spaced 12 days apart:
    # Day 0, Day 12, Day 24.
    # Day 0 to Day 24 is 24 days > max_flight_days (21).
    # Transitive chaining must NOT merge Day 0 and Day 24 into a single infinite flight.
    recs = [
        {
            "record_id": "flight_day0",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "Four Star Year End Furniture Fair",
            "published_at": "2026-11-01T10:00:00Z",
            "sponsors_raw": ["Four Star Industries"],
            "content_url": "https://mothership.sg/fourstar-1",
        },
        {
            "record_id": "flight_day12",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "Four Star Year End Furniture Fair",
            "published_at": "2026-11-13T10:00:00Z",
            "sponsors_raw": ["Four Star Industries"],
            "content_url": "https://mothership.sg/fourstar-2",
        },
        {
            "record_id": "flight_day30",
            "publisher": "Mothership",
            "source_platform": ["website"],
            "title": "Four Star Year End Furniture Fair",
            "published_at": "2026-12-05T10:00:00Z",
            "sponsors_raw": ["Four Star Industries"],
            "content_url": "https://mothership.sg/fourstar-3",
        },
    ]

    clustered = cluster_campaigns_and_packages(recs, max_flight_days=21)
    r_d0 = next(r for r in clustered if r["record_id"] == "flight_day0")
    r_d12 = next(r for r in clustered if r["record_id"] == "flight_day12")
    r_d30 = next(r for r in clustered if r["record_id"] == "flight_day30")

    # Day 0 and Day 12 are within 12 days -> same campaign
    assert r_d0["campaign_id"] == r_d12["campaign_id"]
    # Day 30 is 22 days after Day 12 and 34 days after Day 0 -> distinct flight / cannot be chained
    assert r_d30["campaign_id"] != r_d0["campaign_id"]


