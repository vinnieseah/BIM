"""Unit tests for website scrapers and normalization utilities."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import pytest

from ingestion.website.scraper import (
    canonicalize_url,
    generate_historical_record_id,
    hash_murmur16,
    hash_fnv1a_64_dec16,
    hash_fnv1a_64_hex16,
    hash_mothership_exact,
    hash_concat_32,
    parse_date_to_utc,
    is_in_reporting_window,
    build_sponsored_record,
    normalize_articles,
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
