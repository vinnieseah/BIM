"""Pipeline regression tests: Stage-1 matching + review flags."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from agents.dictionary_manager import (  # noqa: E402
    RESULT_COLUMNS,
    REVIEW_CHECK,
    REVIEW_CRITICAL,
    REVIEW_NONE,
    UNMATCHED_CHECK_REASON,
    compute_review_flag,
)
from agents.industry_classification_agent import IndustryClassificationAgent  # noqa: E402

DICT_PATH = PROJECT_ROOT / "data" / "Dictionary.xlsx"

FALSE_EXACT_PAIRS = [
    ("Mastercard", "VISA"),
    ("InstaChef", "Grain"),
    ("TOUS les JOURS", "Baker's Brew"),
    ("Harvey Norman", "Best Denki"),
    ("Traveloka", "ASA Holidays"),
    ("Firefly Airlines", "Jetstar"),
    ("HDB", "HDB Hub"),
]


@pytest.fixture(scope="module")
def agent():
    if not DICT_PATH.exists():
        pytest.skip("Dictionary.xlsx not found")
    return IndustryClassificationAgent(overall_db_path=DICT_PATH, enable_cache=False)


def test_normalize_sponsor_name():
    n = IndustryClassificationAgent.normalize_sponsor_name
    assert n("  DBS   Bank  ") == "dbs bank"
    assert n("Baker's Brew") == "bakers brew"


def test_exact_true_name_match(agent):
    true_name = str(agent.overall_db.iloc[0]["True Sponsor Name"])
    s1 = agent.stage1_string_match(true_name, allow_fuzzy=False)
    assert s1["match_type"] == "Exact"
    ok, _ = agent.validate_stage1_exact_match(true_name, s1)
    assert ok


def test_exact_alias_match(agent):
    for _, r in agent.overall_db.iterrows():
        aliases = agent._split_name_pool(r.get("Aliases"))
        if aliases:
            s1 = agent.stage1_string_match(aliases[0], allow_fuzzy=False)
            assert s1["match_type"] == "Exact"
            return
    pytest.skip("No aliases in dictionary")


def test_resolve_dictionary_true_name(agent):
    for _, row in agent.overall_db.iterrows():
        sid = row.get("Sponsor ID")
        true_name = str(row.get("True Sponsor Name") or "").strip()
        if sid and true_name and str(sid).strip():
            sid = str(sid).strip()
            assert agent.resolve_dictionary_true_name(sponsor_id=sid) == true_name
            assert agent.resolve_dictionary_true_name(name=true_name) == true_name
            lower = true_name.lower()
            if lower != true_name:
                assert agent.resolve_dictionary_true_name(name=lower) == true_name
            return
    pytest.skip("No sponsor with ID in dictionary")


def test_unknown_sponsor(agent):
    s1 = agent.stage1_string_match("ZZZ Not A Real Sponsor 999", allow_fuzzy=False)
    assert s1["match_type"] == "No Match"


@pytest.mark.parametrize("raw,wrong", FALSE_EXACT_PAIRS)
def test_zero_false_exact(agent, raw, wrong):
    s1 = agent.stage1_string_match(raw, allow_fuzzy=False)
    if s1["match_type"] == "Exact":
        assert s1["matched_name"] != wrong
    else:
        assert (s1.get("matched_name") or "") != wrong


def test_review_flags():
    flag, _ = compute_review_flag(
        sponsor_id="SP0001",
        predicted_industry="Retail",
        canonical_sponsor="Alpha Co",
        confidence=1.0,
        industry_source="stage1_exact",
        context_conflict=False,
        exact_hit=True,
    )
    assert flag == REVIEW_NONE

    flag2, reason = compute_review_flag(
        sponsor_id=None,
        predicted_industry="Retail",
        canonical_sponsor="Brand",
        confidence=0.85,
        industry_source="stage3_assigned",
        context_conflict=False,
        exact_hit=False,
        unmatched=True,
    )
    assert flag2 == REVIEW_CHECK
    assert reason == UNMATCHED_CHECK_REASON

    flag3, _ = compute_review_flag(
        sponsor_id="SP0001",
        predicted_industry="Retail",
        canonical_sponsor="Alpha Co",
        confidence=1.0,
        industry_source="stage1_exact",
        context_conflict=False,
        exact_hit=False,
        exact_validation_failed=True,
    )
    assert flag3 == REVIEW_CRITICAL

    # Stage-3 unmatched stays Check (no feedback-trust auto No Review).
    flag4, _ = compute_review_flag(
        sponsor_id=None,
        predicted_industry="Retail",
        canonical_sponsor="Brand X",
        confidence=0.92,
        industry_source="stage3_assigned",
        context_conflict=False,
        exact_hit=False,
        unmatched=True,
    )
    assert flag4 == REVIEW_CHECK

    # Context-rule source alone must not force Check.
    flag5, _ = compute_review_flag(
        sponsor_id="SP0001",
        predicted_industry="Retail",
        canonical_sponsor="Alpha Co",
        confidence=1.0,
        industry_source="stage1_exact_context",
        context_conflict=False,
        exact_hit=True,
        context_rule_applied=True,
    )
    assert flag5 == REVIEW_NONE


def test_result_columns_layout():
    assert "Record ID" in RESULT_COLUMNS
    assert "Source Channel" in RESULT_COLUMNS
    assert "Review Flag" in RESULT_COLUMNS
    assert "Review Reason Category" in RESULT_COLUMNS
    assert "Analyst Action" not in RESULT_COLUMNS
    assert "Feedback Status" not in RESULT_COLUMNS
    assert "Suggested Analyst Action" not in RESULT_COLUMNS
