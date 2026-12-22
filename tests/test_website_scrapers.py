"""Unit tests for website scrapers, Apify task adapters, and normalization utilities."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import pytest

from pipeline import config
from pipeline.ingestion.website import (
    ApifyAuthError,
    ApifyClient,
    build_website_run_input,
    normalize_articles,
    process_website_item,
)
from pipeline.normalize import (
    build_sponsored_record,
    canonicalize_url,
    generate_historical_record_id,
    hash_concat_32,
    hash_fnv1a_64_dec16,
    hash_fnv1a_64_hex16,
    hash_mothership_exact,
    hash_murmur16,
    is_in_reporting_window,
    parse_date_to_utc,
)


def test_url_canonicalization():
    raw = "https://www.mothership.sg/2026/12/article-title/?utm_source=telegram&utm_medium=social&ref=feed#section"
    canon = canonicalize_url(raw)
    assert "utm_source" not in canon
    assert "utm_medium" not in canon
    assert "ref" not in canon
    assert "#section" not in canon
    assert canon == "https://mothership.sg/2026/12/article-title"


def test_historical_record_id_reproducibility():
    # Verify deterministic hashing across publishers
    ms_url = "https://mothership.sg/2026/12/ai-helping-nurses"
    ms_id = generate_historical_record_id("Mothership", ms_url)
    assert ms_id.startswith("mothership_")
    assert len(ms_id) > 12

    cna_url = "https://www.channelnewsasia.com/brand-studio/making-ai-work-takes-more-technology-6719911"
    cna_id = generate_historical_record_id("CNA", cna_url)
    assert cna_id.startswith("cna_")

    ao_url = "https://www.asiaone.com/lifestyle/sample-branded-story"
    ao_id = generate_historical_record_id("AsiaOne", ao_url)
    assert ao_id.startswith("asiaone_")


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
    assert rec["native_url"] == "https://asiaone.com/brand/sponsored-post"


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
