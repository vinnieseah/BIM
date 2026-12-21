"""BIM V2.2 Classifier Regression Tests."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.bim_v2_2_engine import BIMV22Matcher, clean_safe_exact  # noqa: E402
from agents.bim_v2_2_pipeline import build_v2_2_industry_output  # noqa: E402
from pipeline import (  # noqa: E402
    filter_reclassification_candidates,
    record_classifier_telemetry,
    summarize_classifier_output,
)


@pytest.fixture(scope="module")
def sample_dict_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "sponsor_id": "SP0001",
                "true_name": "AIA Group",
                "primary_industry": "Financial Services (Banking, Insurance, FinTech)",
                "aliases": "AIA|AIA Singapore|AIA HealthShield",
            },
            {
                "sponsor_id": "SP0009",
                "true_name": "Singlife",
                "primary_industry": "Financial Services (Banking, Insurance, FinTech)",
                "aliases": "Aviva|Singlife with Aviva",
            },
            {
                "sponsor_id": "SP0097",
                "true_name": "McDonald's",
                "primary_industry": "Food & Beverage",
                "aliases": "McDonalds|McDonald’s Singapore",
            },
            {
                "sponsor_id": "SP0247",
                "true_name": "Singapore Police Force",
                "primary_industry": "Government & Public Sector",
                "aliases": "SPF",
            },
            {
                "sponsor_id": "SP1464",
                "true_name": "National Crime Prevention Council",
                "primary_industry": "Government & Public Sector",
                "aliases": "NCPC|ScamShield",
            },
            {
                "sponsor_id": "SP1670",
                "true_name": "KGI Securities (Singapore) Pte. Ltd.",
                "primary_industry": "Financial Services (Banking, Insurance, FinTech)",
                "aliases": "KGI Securities|KGI Singapore",
            },
            {
                "sponsor_id": "SP1179",
                "true_name": "PAP Community Foundation",
                "primary_industry": "Education & Training",
                "aliases": "PCF|PCF Sparkletots",
            },
        ]
    )


@pytest.fixture(scope="module")
def matcher(sample_dict_df: pd.DataFrame) -> BIMV22Matcher:
    return BIMV22Matcher(sample_dict_df, enable_gemini=False)


def test_clean_safe_exact_handles_curly_quotes():
    assert clean_safe_exact("McDonald's") == "mcdonalds"
    assert clean_safe_exact("McDonald’s") == "mcdonalds"
    assert clean_safe_exact("“DBS   Bank”") == "dbs bank"
    assert clean_safe_exact("F&N") == "f and n"


def test_kgi_contextual_and_stripped_no_aia_or_singlife_misattribution(matcher: BIMV22Matcher):
    res_kgi = matcher.match(
        "KGI",
        title="How KGI Singapore is expanding wealth management",
        content_text="KGI Securities provides Equities and Forex trading.",
    )
    assert res_kgi["status"] == "resolved"
    assert res_kgi["resolved_sponsor_id"] == "SP1670"
    assert res_kgi["review_flag"] == "No Review"

    res_kgi_sec = matcher.match("KGI Securities", title="KGI Securities outlook", content_text="Trading platform")
    assert res_kgi_sec["status"] == "resolved"
    assert res_kgi_sec["resolved_sponsor_id"] == "SP1670"
    assert res_kgi_sec["review_flag"] == "No Review"


def test_curly_quote_mcdonalds_exact_tier2(matcher: BIMV22Matcher):
    res = matcher.match("McDonald’s", title="McDonald's launches seasonal burger", content_text="Limited time menu")
    assert res["status"] == "resolved"
    assert res["resolved_sponsor_id"] == "SP0097"
    assert res["match_tier"] == "Tier 2: Safe Exact Match"


def test_multi_sponsor_splitting_spf_and_ncpc(matcher: BIMV22Matcher):
    content_df = pd.DataFrame(
        [
            {
                "record_id": "straitstimes_8597098973942771",
                "title": "Beware of investment scams",
                "content_text": "Joint advisory by Singapore Police Force and National Crime Prevention Council.",
                "content_url": "https://www.straitstimes.com/example",
                "sponsors_raw": ["Singapore Police Force; National Crime Prevention Council"],
                "publisher": "The Straits Times",
                "published_at": "2026-11-10T04:00:00Z",
                "page_name": None,
            }
        ]
    )
    out = build_v2_2_industry_output(content_df, matcher)
    assert len(out) == 2
    assert set(out["resolved_sponsor_id"]) == {"SP0247", "SP1464"}
    assert (out["review_flag"] == "No Review").all()


def test_extract_json_dict_handles_prose_and_extra_data():
    raw = (
        'Here is the entity:\n```json\n'
        '{"matched_existing_id": null, "canonical_name": "Acme", '
        '"industry": "Technology & Telecommunications", "confidence": 0.9, "reasoning": "ok"}'
        '\n```\nExtra trailing text {"foo": "bar"}'
    )
    parsed = BIMV22Matcher._extract_json_dict(raw)
    assert parsed is not None
    assert parsed["canonical_name"] == "Acme"
    assert parsed["confidence"] == 0.9


def test_attribution_change_filter_keeps_changed_and_skips_unchanged(matcher: BIMV22Matcher):
    df = pd.DataFrame(
        [
            {
                "record_id": "new_1",
                "title": "New post",
                "content_text": "",
                "sponsors_raw": ["McDonald's"],
                "_is_unclassified": True,
                "_prev_methods": [],
                "_prev_sponsor_ids": [],
                "_prev_normalized_sponsors": [],
                "_has_pending_review": False,
                "_pending_sponsors_raw": [],
            },
            {
                "record_id": "unchanged_pcf",
                "title": "PCF celebration",
                "content_text": "",
                "sponsors_raw": ["PCF Sparkletots"],
                "_is_unclassified": False,
                "_prev_methods": ["Tier 2: Safe Exact Match"],
                "_prev_sponsor_ids": ["SP1179"],
                "_prev_normalized_sponsors": ["PAP Community Foundation"],
                "_has_pending_review": False,
                "_pending_sponsors_raw": [],
            },
            {
                "record_id": "changed_sponsor",
                "title": "Updated sponsor",
                "content_text": "",
                "sponsors_raw": ["McDonald's"],
                "_is_unclassified": False,
                "_prev_methods": ["Tier 2: Safe Exact Match"],
                "_prev_sponsor_ids": ["SP0001"],
                "_prev_normalized_sponsors": ["AIA Group"],
                "_has_pending_review": False,
                "_pending_sponsors_raw": [],
            },
            {
                "record_id": "blank_now_populated",
                "title": "Post gained sponsor later",
                "content_text": "",
                "sponsors_raw": ["Singlife"],
                "_is_unclassified": False,
                "_prev_methods": ["Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)"],
                "_prev_sponsor_ids": [],
                "_prev_normalized_sponsors": ["Missing (Confirmed Ad - Unidentifiable Brand)"],
                "_has_pending_review": True,
                "_pending_sponsors_raw": [],
            },
            {
                "record_id": "unchanged_pending_blank",
                "title": "Still blank ad",
                "content_text": "",
                "sponsors_raw": [],
                "_is_unclassified": False,
                "_prev_methods": ["Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)"],
                "_prev_sponsor_ids": [],
                "_prev_normalized_sponsors": ["Missing (Confirmed Ad - Unidentifiable Brand)"],
                "_has_pending_review": True,
                "_pending_sponsors_raw": [],
            },
        ]
    )
    filtered = filter_reclassification_candidates(df, matcher)
    assert set(filtered["record_id"]) == {"new_1", "changed_sponsor", "blank_now_populated"}


def test_prize_brand_non_sponsor_recovery_mocked(sample_dict_df: pd.DataFrame):
    m = BIMV22Matcher(sample_dict_df, enable_gemini=False)
    mock_resp = SimpleNamespace(
        text='{"sponsorship_assessment": "confirmed_no_identifiable_sponsor", "sponsor_names": [], "confidence": 0.9, "reasoning": "Grab and Sony are contest prizes"}',
        usage_metadata=None,
        candidates=[],
    )
    m.ai_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: mock_resp)
    )
    res = m._recover_missing_sponsors_multi(
        "[Ad] New Everyday Life Quest: win S$4,000 in Grab vouchers & Sony headphones",
        "Complete quests to win prizes",
        "",
        "",
    )
    assert len(res) == 1
    assert res[0]["match_tier"] == "Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)"


def test_real_dictionary_zero_exact_collisions_if_present():
    dict_path = PROJECT_ROOT / "data" / "Dictionary.xlsx"
    if not dict_path.exists():
        pytest.skip("Dictionary.xlsx not present")
    xl = pd.ExcelFile(dict_path)
    sheet = "Dictionary" if "Dictionary" in xl.sheet_names else xl.sheet_names[0]
    df = pd.read_excel(xl, sheet_name=sheet)
    m = BIMV22Matcher(df, enable_gemini=False)
    assert len(m.sponsors) >= 1700


def test_pandas_nullable_pd_na_safety_matches_db_dtypes():
    dict_df = pd.DataFrame(
        {
            "sponsor_id": pd.Series(["SP0001"], dtype="string"),
            "true_name": pd.Series(["AIA Group"], dtype="string"),
            "primary_industry": pd.Series(["Financial Services (Banking, Insurance, FinTech)"], dtype="string"),
            "aliases": pd.Series(["AIA"], dtype="string"),
            "subsumed_under_id": pd.Series([pd.NA], dtype="string"),
            "is_event": pd.Series([pd.NA], dtype="boolean"),
        }
    )
    m = BIMV22Matcher(dict_df, enable_gemini=False)
    content_df = pd.DataFrame(
        {
            "record_id": pd.Series(["rec_na_1"], dtype="string"),
            "title": pd.Series(["AIA health"], dtype="string"),
            "content_text": pd.Series([pd.NA], dtype="string"),
            "content_url": pd.Series([pd.NA], dtype="string"),
            "page_name": pd.Series([pd.NA], dtype="string"),
            "sponsors_raw": [["AIA"]],
        }
    )
    out = build_v2_2_industry_output(content_df, m)
    assert len(out) == 1
    assert out.iloc[0]["resolved_sponsor_id"] == "SP0001"


def test_usage_stats_tracks_grounding_billing_cached_thinking_and_failures(sample_dict_df: pd.DataFrame):
    m = BIMV22Matcher(sample_dict_df, enable_gemini=False)
    # Response 1: Grounded with actual grounding_chunks -> billed as 1 grounded prompt
    r1 = SimpleNamespace(
        usage_metadata=SimpleNamespace(
            prompt_token_count=120,
            candidates_token_count=45,
            cached_content_token_count=30,
            thoughts_token_count=15,
        ),
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    web_search_queries=["q1", "q2"],
                    grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri="https://example.com"))],
                    grounding_supports=[],
                )
            )
        ],
    )
    m._record_usage(r1, "grounded_research")

    # Response 2: Grounded call where search returned zero chunks/supports -> not billed as grounded prompt
    r2 = SimpleNamespace(
        usage_metadata=SimpleNamespace(
            prompt_token_count=80,
            candidates_token_count=20,
            cached_content_token_count=0,
            thoughts_token_count=0,
        ),
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    web_search_queries=["q3"],
                    grounding_chunks=[],
                    grounding_supports=[],
                )
            )
        ],
    )
    m._record_usage(r2, "grounded_research")

    assert m.usage_stats["gemini_calls"] == 2
    assert m.usage_stats["grounded_research_calls"] == 2
    assert m.usage_stats["grounding_search_queries"] == 3
    assert m.usage_stats["grounded_prompts_billed"] == 1
    assert m.usage_stats["input_tokens"] == 200
    assert m.usage_stats["output_tokens"] == 65
    assert m.usage_stats["cached_tokens"] == 30
    assert m.usage_stats["thinking_tokens"] == 15

    # Failed call increments failed_calls
    m.ai_client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: (_ for _ in ()).throw(RuntimeError("boom"))))
    m._recover_missing_sponsors_multi("Title", "Body", "", "")
    assert m.usage_stats["failed_calls"] == 1


def test_attribution_unchanged_recognizes_prefix_alias_like_pcf40(matcher: BIMV22Matcher):
    df = pd.DataFrame(
        [
            {
                "record_id": "cna_pcf40",
                "title": "PCF Sparkletots 40th anniversary",
                "content_text": "Preschool milestone",
                "sponsors_raw": ["PCF40"],
                "_is_unclassified": False,
                "_prev_methods": ["Tier 1: Exact Match"],
                "_prev_sponsor_ids": ["SP1179"],
                "_prev_normalized_sponsors": ["PAP Community Foundation"],
                "_has_pending_review": False,
                "_pending_sponsors_raw": [],
            }
        ]
    )
    filtered = filter_reclassification_candidates(df, matcher)
    assert filtered.empty


def test_summarize_classifier_output_and_legacy_guard():
    content_df = pd.DataFrame(
        [
            {"record_id": "r1", "publisher": "AsiaOne"},
            {"record_id": "r2", "publisher": "CNA"},
        ]
    )
    out_df = pd.DataFrame(
        [
            {"record_id": "r1", "method": "Tier 2: Safe Exact Match", "review_flag": "No Review"},
            {"record_id": "r2", "method": "stage3_assigned", "review_flag": "Resolve"},
        ]
    )
    s = summarize_classifier_output(out_df, content_df)
    assert s["method_counts"] == {"Tier 2: Safe Exact Match": 1, "stage3_assigned": 1}
    assert s["unexpected_legacy_methods"] == ["stage3_assigned"]
    assert s["by_publisher"]["AsiaOne"]["no_review"] == 1
    assert s["by_publisher"]["CNA"]["review_flagged"] == 1


def test_record_classifier_telemetry_idempotent_on_retry(monkeypatch):
    import pipeline as pipeline_mod

    stored = {"run_1": {"ingestion": {"new_records": 4}}}

    def fake_query_to_df(client, sql, job_config=None, bq_stats=None):
        return pd.DataFrame([{"pipeline_run_id": "run_1", "telemetry_str": '{"ingestion": {"new_records": 4}}'}])

    monkeypatch.setattr(pipeline_mod, "_query_to_df", fake_query_to_df)
    executed_params = []

    class _FakeJob:
        def result(self):
            return None

    class _FakeClient:
        def query(self, sql, job_config=None):
            params = {p.name: p.value for p in (job_config.query_parameters if job_config else [])}
            executed_params.append(params)
            if "telemetry_json" in params:
                import json
                stored["run_1"] = json.loads(params["telemetry_json"])
            return _FakeJob()

    client = _FakeClient()
    tel = {"engine": "BIMV22Matcher", "records": {"processed": 5, "routed_to_dashboard_review": 1}, "duration_s": 2.0}
    record_classifier_telemetry(client, "p", "d", tel, pipeline_run_id="run_1", workflow_execution_id="wf_1")
    record_classifier_telemetry(client, "p", "d", tel, pipeline_run_id="run_1", workflow_execution_id="wf_1")

    assert len(executed_params) == 2
    assert stored["run_1"]["ingestion"] == {"new_records": 4}
    assert stored["run_1"]["classifier"]["engine"] == "BIMV22Matcher"


def test_space_delimited_cosponsor_split_imda_sbf_no_false_splits():
    dict_df = pd.DataFrame(
        [
            {"sponsor_id": "SP0189", "true_name": "Infocomm Media Development Authority", "primary_industry": "Government & Public Sector", "aliases": ["IMDA"]},
            {"sponsor_id": "SP1534", "true_name": "Singapore Business Federation", "primary_industry": "Non-Profit, Associations & NGOs", "aliases": ["SBF"]},
            {"sponsor_id": "SP0734", "true_name": "HSBC Life", "primary_industry": "Financial Services (Banking, Insurance, FinTech)", "aliases": ["HSBC"]},
        ]
    )
    m = BIMV22Matcher(dict_df, enable_gemini=False, enable_cta_fetch=False)

    # Space-delimited co-sponsor shorthand splits cleanly into deterministic IDs
    res_split = m.match_record(["imda sbf"], title="Digital Trade Forum")
    assert [r["resolved_sponsor_id"] for r in res_split] == ["SP0189", "SP1534"]
    assert all(r["review_flag"] == "No Review" for r in res_split)

    # Full known multi-word sponsor name MUST NOT split
    res_single = m.match_record(["HSBC Life"], title="Wealth Report")
    assert len(res_single) == 1
    assert res_single[0]["resolved_sponsor_id"] == "SP0734"


def test_cta_url_hint_recovers_canonical_linked_article_without_ai(monkeypatch):
    dict_df = pd.DataFrame(
        [
            {"sponsor_id": "SP0184", "true_name": "Home Team Science and Technology Agency", "primary_industry": "Government & Public Sector", "aliases": ["HTX", "Home Team"]},
        ]
    )
    m = BIMV22Matcher(
        dict_df,
        enable_gemini=False,
        url_sponsor_hints={"https://mothership.sg/2026/11/home-team-festival-suntec/": ["Home Team"]},
        enable_cta_fetch=True,
    )
    monkeypatch.setattr(
        "agents.bim_v2_2_engine.fetch_cta_page_context",
        lambda u: {
            "original_url": u,
            "resolved_url": "https://mothership.sg/2026/11/home-team-festival-suntec/?utm_source=tele",
            "canonical_url": "https://mothership.sg/2026/11/home-team-festival-suntec",
            "title": "Home Team Festival 2026 at Suntec",
            "description": "",
            "walled_social": "",
        },
    )
    res = m.match_record([], title="Home Team Festival", content_text="[Ad] Visit Suntec bit.ly/3VbW0SG")
    assert len(res) == 1
    assert res[0]["resolved_sponsor_id"] == "SP0184"
    assert res[0]["review_flag"] == "No Review"


def test_summarize_classifier_output_includes_review_reason_and_missing_raw():
    content_df = pd.DataFrame(
        [
            {"record_id": "r1", "publisher": "AsiaOne", "sponsors_raw": ["DBS"]},
            {"record_id": "r2", "publisher": "Mothership", "sponsors_raw": []},
            {"record_id": "r3", "publisher": "The Straits Times", "sponsors_raw": ["Alpine Surgical"]},
        ]
    )
    out_df = pd.DataFrame(
        [
            {"record_id": "r1", "method": "Tier 2: Safe Exact Match", "review_flag": "No Review"},
            {"record_id": "r2", "method": "Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)", "review_flag": "Resolve"},
            {"record_id": "r3", "method": "Tier 6: Grounded Gemini New Entity", "review_flag": "Resolve"},
        ]
    )
    s = summarize_classifier_output(out_df, content_df)
    assert s["review_reason_breakdown"]["missing_original_sponsor"] == 1
    assert s["review_reason_breakdown"]["genuine_new_sponsor"] == 1
    assert s["by_publisher"]["Mothership"]["original_missing_sponsor"] == 1
    assert s["by_publisher"]["AsiaOne"]["original_missing_sponsor"] == 0


def test_compute_dictionary_fingerprint_handles_ndarray_aliases():
    import numpy as np
    from pipeline import compute_dictionary_fingerprint

    df = pd.DataFrame(
        [
            {"sponsor_id": "SP0001", "normalized_sponsor": "AIA", "industry": "Financial", "aliases": np.array(["AIA Group", "AIA SG"])},
            {"sponsor_id": "SP0002", "normalized_sponsor": "DBS", "industry": "Financial", "aliases": None},
        ]
    )
    fp = compute_dictionary_fingerprint(df)
    assert fp["count"] == 2
    assert len(fp["sha256"]) == 64


def test_recover_missing_sponsor_handles_string_confidence_in_grounded_pass(monkeypatch):
    import json as _json
    from types import SimpleNamespace

    dict_df = pd.DataFrame(
        [
            {
                "sponsor_id": "SP0789",
                "true_name": "DesignSingapore Council",
                "primary_industry": "Government & Public Sector",
                "aliases": ["DesignSingapore"],
            }
        ]
    )
    m = BIMV22Matcher(dict_df, enable_gemini=False, enable_cta_fetch=True)
    monkeypatch.setattr(
        "agents.bim_v2_2_engine.fetch_cta_page_context",
        lambda u: {
            "original_url": u,
            "resolved_url": "https://rsvp.getout.events/events/nelbd-quest",
            "canonical_url": "https://rsvp.getout.events/events/nelbd-quest",
            "title": "New Everyday Life, By Design Quest",
            "description": "Register now",
            "walled_social": "",
        },
    )

    calls = []

    def fake_generate_content(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            payload = {
                "sponsorship_assessment": "insufficient_evidence",
                "sponsor_names": [],
                "confidence": "low",
                "reasoning": "Only prize brands in copy.",
            }
        else:
            payload = {
                "sponsorship_assessment": "explicit_sponsor",
                "sponsor_names": ["DesignSingapore Council", "Mothership.sg"],
                "confidence": "high",
                "reasoning": "Organized by DesignSingapore Council and featured on Mothership.sg.",
            }
        return SimpleNamespace(text=_json.dumps(payload), usage_metadata=None)

    m.ai_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    res = m.match_record(
        [],
        title="[Ad] Complete this quest",
        content_text="[Ad] Win Grab vouchers and Sony headphones at https://rsvp.getout.events/events/nelbd-quest",
        publisher="Mothership",
    )
    assert len(calls) == 2
    assert len(res) == 1
    assert res[0]["resolved_sponsor_id"] == "SP0789"
    assert res[0]["review_flag"] == "No Review"
    assert "Grounded CTA Sponsor Recovery" in res[0]["match_tier"]


def test_home_team_festival_and_activesg_and_solis_luma_candidates():
    dict_df = pd.DataFrame(
        [
            {
                "sponsor_id": "SP0184",
                "true_name": "Home Team Science and Technology Agency",
                "primary_industry": "Government & Public Sector",
                "aliases": ["Htx", "Home Team Science & Technology Agency"],
            },
            {
                "sponsor_id": "SP0209",
                "true_name": "Ministry of Home Affairs",
                "primary_industry": "Government & Public Sector",
                "aliases": ["MHA", "Ministry of Home Affairs (MHA)"],
            },
            {
                "sponsor_id": "SP0250",
                "true_name": "Sport Singapore",
                "primary_industry": "Government & Public Sector",
                "aliases": ["SportSG", "Singapore Sports Council"],
            },
            {
                "sponsor_id": "SP1203",
                "true_name": "Solis & Luma",
                "primary_industry": "Healthcare & Wellness",
                "aliases": [],
            },
        ]
    )
    m = BIMV22Matcher(dict_df, enable_gemini=False)

    # Collective Home Team Festival resolves to Ministry of Home Affairs (SP0209), never HTX (SP0184)
    res_htf = m.match(
        "Home Team",
        title="Home Team Festival returns with SCDF, SPF, ICA and HTX showcases",
        content_text="Celebrate One Home Team across Singapore Police Force, SCDF and ICA.",
    )
    assert res_htf["status"] == "resolved"
    assert res_htf["resolved_sponsor_id"] == "SP0209"
    assert res_htf["review_flag"] == "No Review"

    # Explicit HTX sponsor still resolves to SP0184
    res_htx = m.match("HTX", title="HTX AI lab", content_text="Home Team Science and Technology Agency innovation")
    assert res_htx["resolved_sponsor_id"] == "SP0184"

    # ActiveSG resolves contextually to Sport Singapore (SP0250)
    res_asg = m.match("ActiveSG", title="How to spend your ActiveSG credits", content_text="SportSG gym and swim passes")
    assert res_asg["status"] == "resolved"
    assert res_asg["resolved_sponsor_id"] == "SP0250"

    # Distinctive token overlap surfaces SP1203 Solis & Luma for both breast care / imaging names
    cand_ids = [c["sponsor_id"] for c in m._top_dictionary_candidates("Solis Breast Care and Surgery Centre")]
    assert "SP1203" in cand_ids
    cand_ids_luma = [c["sponsor_id"] for c in m._top_dictionary_candidates("Luma Women's Imaging Centre")]
    assert "SP1203" in cand_ids_luma


def test_huginn_direct_url_relationship_hint_recovery():
    dict_df = pd.DataFrame(
        [
            {
                "sponsor_id": "SP0215",
                "true_name": "Ministry of Law",
                "primary_industry": "Government & Public Sector",
                "aliases": ["MinLaw"],
            },
        ]
    )
    m = BIMV22Matcher(
        dict_df,
        enable_gemini=False,
        url_sponsor_hints={
            "https://straitstimes.com/singapore/200-years-of-law-legal-system-minlaw": ["Ministry of Law"]
        },
    )
    res = m._recover_missing_sponsors_multi(
        title="200 years of law in Singapore",
        content_text="How Singapore's legal system shaped the nation.",
        content_url="https://www.straitstimes.com/singapore/200-years-of-law-legal-system-minlaw?utm_source=fb",
        publisher="The Straits Times",
    )
    assert len(res) == 1
    assert res[0]["resolved_sponsor_id"] == "SP0215"
    assert res[0]["review_flag"] == "No Review"
    assert "Tier 5: Huginn URL Relationship" in res[0]["match_tier"]


