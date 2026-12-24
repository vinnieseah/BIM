"""Unit tests for website scrapers, Apify task adapters, and normalization utilities."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import pytest

from pipeline import config
from pipeline.ingestion.website import (
    ApifyClient,
    build_website_run_input,
    normalize_articles,
    process_website_item,
)
from pipeline.normalize import (
    build_sponsored_record,
    canonicalize_url,
    generate_historical_record_id,
    is_in_reporting_window,
    parse_date_to_utc,
)


def test_url_canonicalization():
    # WordPress publisher URLs must retain trailing slashes
    raw_ms = "https://www.mothership.sg/2026/12/article-title/?utm_source=telegram&utm_medium=social&ref=feed#section"
    canon_ms = canonicalize_url(raw_ms)
    assert "utm_source" not in canon_ms
    assert "utm_medium" not in canon_ms
    assert "ref" not in canon_ms
    assert "#section" not in canon_ms
    assert canon_ms == "https://mothership.sg/2026/12/article-title/"

    # Non-WordPress domains (e.g. CNA, ST) strip trailing slashes
    raw_cna = "https://channelnewsasia.com/brand-studio/making-ai-work/?utm_campaign=brand"
    canon_cna = canonicalize_url(raw_cna)
    assert canon_cna == "https://www.channelnewsasia.com/brand-studio/making-ai-work"


def test_historical_record_id_reproducibility():
    # Verify deterministic hashing across all 9 publishers against BigQuery historical hashes
    ms_url = "https://mothership.sg/2026/12/singapore-asean-chair-2027-ad/"
    assert generate_historical_record_id("Mothership", ms_url) == "mothership_2052583187577545"

    vp_url = "https://vulcanpost.com/914774/sidec-token-x-accelerator-winners-malaysian-startups-pitched-hong-kong/"
    assert generate_historical_record_id("Vulcan Post", vp_url) == "vulcanpost_1207785044386970"

    msn_url = "https://mustsharenews.com/gain-city-tampines/"
    assert generate_historical_record_id("MustShareNews", msn_url) == "mustsharenews_3554317959989297"

    rice_url = "https://www.ricemedia.co/is-singapore-easier-to-get-around-than-it-used-to-be/"
    assert generate_historical_record_id("RICE Media", rice_url) == "rice_6024299908835528"

    cna_url = "https://www.channelnewsasia.com/brand-studio/making-ai-work-takes-more-technology-6719911"
    assert generate_historical_record_id("CNA", cna_url) == "cna_b5ea9f111da7481f"

    st_url = "https://www.straitstimes.com/asia/what-south-east-asias-small-businesses-need-for-ai-era-mastercard"
    assert generate_historical_record_id("The Straits Times", st_url) == "straitstimes_2596778988395603"

    bt_url = "https://www.businesstimes.com.sg/companies-markets/transport-logistics/business-travel-corporate-bookings-malaysia-airlines"
    assert generate_historical_record_id("The Business Times", bt_url) == "businesstimes_f150451b1804761f"

    ao_url = "https://www.asiaone.com/lifestyle/four-star-ang-mo-kio-christmas-mega-sale"
    assert generate_historical_record_id("AsiaOne", ao_url) == "asiaone_5462591627473240"

    days_url = "https://www.8days.sg/seeanddo/thingstodo/kallang-wave-mall-cheers-2027-advertorial-2026-866436"
    assert generate_historical_record_id("8days", days_url) == "8days_3569356900325663"


def test_date_parsing_and_reporting_window():
    sgt = timezone(timedelta(hours=8))
    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=sgt).astimezone(timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=sgt).astimezone(timezone.utc)

    # In window
    dt_in = parse_date_to_utc("2026-12-15T12:00:00+08:00")
    assert is_in_reporting_window(dt_in, w_start, w_end) is True

    # Before window
    dt_before = parse_date_to_utc("2026-12-10T00:00:00+08:00")
    assert is_in_reporting_window(dt_before, w_start, w_end) is False

    # After window
    dt_after = parse_date_to_utc("2026-12-22T00:00:00+08:00")
    assert is_in_reporting_window(dt_after, w_start, w_end) is False


def test_build_sponsored_record():
    rec = build_sponsored_record(
        publisher="AsiaOne",
        url="https://www.asiaone.com/brand/sponsored-post",
        title="Test Sponsored Story",
        published_at=datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc),
        content_text="Sample text about a brand campaign.",
        raw_sponsors=["Samsung", "samsung"],
        sponsorship_evidence="This article is brought to you by Samsung.",
    )
    assert rec["publisher"] == "AsiaOne"
    assert rec["record_id"].startswith("asiaone_")
    assert rec["sponsors_raw"] == ["Samsung"]  # deduplicated
    assert rec["sponsorship_status"] == "confirmed"
    assert rec["source_platform"] == ["website"]
    assert rec["content_url"] == "https://www.asiaone.com/brand/sponsored-post"


def test_normalize_articles_deduplication():
    raw_articles = [
        {
            "publisher": "Mothership",
            "url": "https://mothership.sg/2026/12/sample/?utm_source=tg",
            "title": "Story A",
            "published_at": "2026-12-15T10:00:00Z",
            "sponsors_raw": ["DBS"],
        },
        {
            "publisher": "Mothership",
            "url": "https://mothership.sg/2026/12/sample/",
            "title": "Story A Duplicate",
            "published_at": "2026-12-15T10:00:00Z",
            "sponsors_raw": ["DBS"],
        },
    ]
    normalized = normalize_articles(raw_articles)
    assert len(normalized) == 1
    assert normalized[0]["record_id"].startswith("mothership_")


def test_apify_task_ids_config():
    assert len(config.WEBSITE_TASKS) == 9
    expected_tasks = {
        "MustShareNews": "IXc0ficj4uThrBowZ",
        "CNA": "I7qAsUsYyqFWdBOGJ",
        "RICE Media": "jgkftmj3hDbb5yMdm",
        "Vulcan Post": "YxzEQWtFTXneM6sXf",
        "Mothership": "4BHeBskW8JOoxF7YF",
        "8days": "vQpzaO7koD1lxfaWC",
        "AsiaOne": "VTIWQU5xhIia3D0xG",
        "The Business Times": "RC1gMGda9XqvgsnKH",
        "The Straits Times": "VmkYTRhKWXq0v4CIQ",
    }
    assert config.WEBSITE_TASKS == expected_tasks


def test_build_website_run_input():
    saved_input = {"maxItems": 100, "customData": {"existingKey": "value"}}
    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

    run_input = build_website_run_input(saved_input, w_start, w_end)
    assert run_input["maxItems"] == 100
    assert "customData" in run_input
    custom = run_input["customData"]
    assert custom["existingKey"] == "value"
    assert "windowStart" in custom
    assert "windowEnd" in custom
    assert custom["windowTimezone"] == "Asia/Singapore"
    assert custom["windowEndExclusive"] is True


def test_process_website_item():
    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

    raw_item = {
        "publisher": "channelnewsasia",
        "url": "https://www.channelnewsasia.com/brand-studio/making-ai-work-6719911",
        "title": "Making AI work takes more than technology",
        "published_at": "2026-12-18T01:27:41Z",
        "sponsors_raw": ["NCS", "NCS"],
    }
    record, reason = process_website_item(raw_item, "CNA", w_start, w_end)
    assert reason is None
    assert record is not None
    assert record["publisher"] == "CNA"  # Normalized to canonical name
    assert record["record_id"].startswith("cna_")
    assert record["sponsors_raw"] == ["NCS"]
    assert record["source_platform"] == ["website"]
    assert record["content_type"] == "article"

    # Out of window item should be rejected with 'outside_window'
    old_item = {
        "publisher": "CNA",
        "url": "https://www.channelnewsasia.com/brand-studio/old-story",
        "title": "Old Story",
        "published_at": "2026-11-01T00:00:00Z",
    }
    rec_old, reason_old = process_website_item(old_item, "CNA", w_start, w_end)
    assert rec_old is None
    assert reason_old == "outside_window"


def test_apify_client_zero_credential_leakage():
    secret_token = "apify_api_SecretTokenDoNotLeak9999"
    client = ApifyClient(token=secret_token)
    sanitized = client._sanitize(f"Error occurred with token {secret_token} on request")
    assert secret_token not in sanitized
    assert "[REDACTED]" in sanitized


def test_normalize_sponsors_raw_no_artificial_expansion():
    from pipeline.normalize import normalize_sponsors_raw

    # "gov" should normalize to "gov.sg" without injecting "Ministry of Foreign Affairs"
    res = normalize_sponsors_raw(["gov"])
    assert res == ["gov.sg"]
    assert "Ministry of Foreign Affairs" not in res


def test_process_website_item_retains_empty_sponsors():
    # Sponsored listing placements without identifiable sponsors must be retained (no silent drops)
    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

    raw_item = {
        "publisher": "The Straits Times",
        "url": "https://www.straitstimes.com/singapore/sponsored-feature-without-sponsor",
        "title": "Unidentified Sponsor Feature",
        "published_at": "2026-12-16T12:00:00Z",
        "sponsors_raw": [],
        "sponsorship_evidence": "Sponsored feature",
    }
    record, reason = process_website_item(raw_item, "The Straits Times", w_start, w_end)
    assert reason is None
    assert record is not None
    assert record["sponsors_raw"] == []
    assert record["sponsorship_status"] == "confirmed"


def test_process_website_item_no_hardcoded_marigold():
    # Marigold article should NOT have hardcoded sponsor injection
    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

    raw_item = {
        "publisher": "The Straits Times",
        "url": "https://www.straitstimes.com/singapore/marigold-how-fresh-is-your-milk",
        "title": "How Fresh Is Your Milk",
        "published_at": "2026-12-16T12:00:00Z",
        "sponsors_raw": [],
    }
    record, reason = process_website_item(raw_item, "The Straits Times", w_start, w_end)
    assert reason is None
    assert record is not None
    assert record["sponsors_raw"] == []  # Not hardcoded to ["MARIGOLD"]


def test_apify_debug_item_filtering():
    from pipeline.ingestion.website import _ingest_single_website_publisher

    # Mock client returning debug and error crawler items along with one valid article
    class MockApifyClient:
        def get_task(self, tid):
            return {"input": {}}

        def run_task_and_get_dataset(self, publisher_name, task_id, run_input):
            items = [
                {"#debug": {"crawler": "request_started"}, "url": "https://cna.asia/debug"},
                {"#error": {"message": "page timed out"}, "error": True},
                {
                    "publisher": "CNA",
                    "url": "https://www.channelnewsasia.com/brand-studio/sample-story",
                    "title": "Sample Valid Story",
                    "published_at": "2026-12-16T10:00:00Z",
                    "sponsors_raw": ["GovTech"],
                },
            ]
            return items, {"apify_run_id": "run_123", "apify_dataset_id": "ds_123"}

    w_start = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    w_end = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

    pub, records, stats = _ingest_single_website_publisher(
        "CNA", "task_cna", MockApifyClient(), w_start, w_end
    )
    assert pub == "CNA"
    assert len(records) == 1
    assert stats["raw"] == 1  # Debug records excluded from raw count
    assert stats["valid"] == 1
    assert stats["status"] == "SUCCESS"
    assert records[0]["sponsors_raw"] == ["GovTech"]
