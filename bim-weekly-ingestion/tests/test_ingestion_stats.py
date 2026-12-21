"""Tests for ingestion statistics classification and safe null protection."""

from ingestion_stats import (
    SPONSORS_BUSINESS_FIELDS,
    classify_records,
    has_meaningful_change,
)


def test_updated_record_classification():
    existing_map = {
        "web_0000000000000001": {
            "record_id": "web_0000000000000001",
            "title": "Old Article Title",
            "publisher": "AsiaOne",
            "published_at": "2026-07-28T02:00:00.000Z",
            "sponsors_raw": ["Brand A"],
        }
    }

    incoming_rows = [
        {
            "record_id": "web_0000000000000001",
            "title": "New Article Title",  # Changed title
            "publisher": "AsiaOne",
            "published_at": "2026-07-28T02:00:00.000Z",
            "sponsors_raw": ["Brand A"],
            "scraped_at": "2026-08-10T12:00:00Z",
        }
    ]

    added, updated, unchanged = classify_records(
        incoming_rows=incoming_rows,
        existing_rows_map=existing_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )

    assert added == 0
    assert updated == 1, "Title change must classify as Updated"
    assert unchanged == 0


def test_null_protection_does_not_count_as_change():
    existing_map = {
        "web_0000000000000001": {
            "record_id": "web_0000000000000001",
            "title": "Article Title",
            "published_at": "2026-07-28T02:00:00.000Z",
            "published_end": "2026-08-01T00:00:00.000Z",
            "sponsors_raw": ["Brand A"],
        }
    }

    incoming_rows = [
        {
            "record_id": "web_0000000000000001",
            "title": "Article Title",
            "published_at": "2026-07-28T02:00:00.000Z",
            "published_end": None,  # Incoming is None; should NOT overwrite existing value
            "sponsors_raw": ["Brand A"],
            "scraped_at": "2026-08-03T12:00:00.000Z",  # Timestamp changed, but business fields identical
        }
    ]

    added, updated, unchanged = classify_records(
        incoming_rows=incoming_rows,
        existing_rows_map=existing_map,
        business_fields=SPONSORS_BUSINESS_FIELDS,
    )

    assert added == 0
    assert updated == 0, "Operational timestamp change or incoming null must NOT count as update"
    assert unchanged == 1


if __name__ == "__main__":
    test_updated_record_classification()
    test_null_protection_does_not_count_as_change()
    print("ALL ingestion stats tests PASSED!")
