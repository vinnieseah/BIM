"""Unit tests for Telegram commercial disclosure detection and entity extraction."""
from __future__ import annotations

import pytest
from pipeline.ingestion.sponsor_detection import (
    detect_commercial_disclosure,
    extract_cta_urls,
)


def test_detect_brought_to_you_by():
    text = "Enjoy 50% off all drinks this weekend! 🍹\n\nBrought to you by Starbucks."
    res = detect_commercial_disclosure(text, publisher="Mothership")
    assert res["is_commercial"] is True
    assert "Starbucks" in res["raw_sponsors"]
    assert "Brought to you by" in res["evidence"]


def test_detect_sponsored_by():
    text = "Discover the latest electric vehicles on display.\n\nSponsored by BYD Singapore."
    res = detect_commercial_disclosure(text, publisher="The Straits Times")
    assert res["is_commercial"] is True
    assert "BYD Singapore" in res["raw_sponsors"]


def test_detect_advertorial():
    text = "Here are 5 ways to secure your dream home.\n\n[Advertorial]"
    res = detect_commercial_disclosure(text, publisher="8days")
    assert res["is_commercial"] is True
    assert res["disclosure_type"] == "advertorial_disclosure"


def test_detect_bracket_ad_tag():
    text = "[Ad] Don't fall for phishing scams! Protect yourself at bit.ly/scam-shield."
    res = detect_commercial_disclosure(text, publisher="Mothership")
    assert res["is_commercial"] is True
    assert res["disclosure_type"] == "explicit_tag"


def test_non_sponsored_editorial_mention():
    text = (
        "Apple released its quarterly earnings today, reporting a 10% increase in revenue. "
        "CEO Tim Cook remarked that demand in Asia remained resilient."
    )
    res = detect_commercial_disclosure(text, publisher="The Business Times")
    assert res["is_commercial"] is False
    assert res["raw_sponsors"] == []


def test_extract_cta_urls():
    text = "Check out the deals here: https://bit.ly/deal123 and learn more at https://mothership.sg/promo"
    urls = extract_cta_urls(text)
    assert len(urls) == 2
    assert "https://bit.ly/deal123" in urls
    assert "https://mothership.sg/promo" in urls


def test_unresolved_sponsored_telegram_post():
    # Post has explicit [Ad] disclosure tag, but no explicit brand mentioned in text
    text = "[Ad] Big weekend flash deals are here! Don't miss out on exclusive discounts."
    res = detect_commercial_disclosure(text, publisher="Mothership")
    assert res["is_commercial"] is True
    assert res["disclosure_type"] == "explicit_tag"
    assert "explicit_tag" in res["disclosure_type"]
    # No fabricated sponsor
    assert res["raw_sponsors"] == []

