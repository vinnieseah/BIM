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

