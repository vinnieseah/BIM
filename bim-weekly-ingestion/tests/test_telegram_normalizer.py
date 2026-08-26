"""Unit tests for Telegram normalizer and deduplication rules."""

from __future__ import annotations

from normalizers.telegram_normalizer import (
    classify_sponsored,
    normalize_row,
    stable_record_id,
    telegram_post_url,
    validate_normalized_row,
)


def test_telegram_record_id_generation():
    rec_id1 = stable_record_id("1001", 501)
    rec_id2 = stable_record_id("1001", 501)
    rec_id3 = stable_record_id("1001", 502)

    assert rec_id1.startswith("telegram_")
    assert len(rec_id1) == 25  # telegram_ (9) + 16 digits
    assert rec_id1 == rec_id2
    assert rec_id1 != rec_id3


def test_telegram_post_url():
    assert telegram_post_url("The Business Times", 1234) == "https://t.me/BizTimes/1234"
    assert telegram_post_url("Mothership", 88) == "https://t.me/mothershipsg/88"


def test_telegram_classification_and_normalization():
    item = {
        "source_name": "Mothership",
        "source_id": "1002",
        "id": 99,
        "text": "Great deal for everyone! [AD] Check this out",
        "date": "2026-08-05T10:00:00Z",
        "processed_at": "2026-08-05T10:05:00Z",
        "media_url": "https://example.com/image.jpg",
    }

    reason = classify_sponsored(item)
    assert reason == "mothership_[ad]"

    norm = normalize_row(item, reason)
    validate_normalized_row(norm)

    assert norm["record_id"].startswith("telegram_")
    assert norm["source_platform"] == ["telegram"]
    assert norm["publisher"] == "Mothership"
    assert norm["content_url"] == "https://t.me/mothershipsg/99"
    assert norm["content_type"] == "image"
    assert norm["published_at"] == "2026-08-05T10:00:00.000Z"
