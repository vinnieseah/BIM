"""Unit and validation tests for BIM Weekly Ingestion Pipeline modules."""

import sys
from datetime import datetime, timezone
from config import (
    canonical_publisher,
    normalize_sponsors_raw,
    parse_timestamp,
    to_utc_iso,
    SGT_TZ,
)
from date_windows import get_weekly_datetime_window
from apify_client import ApifyClient
from website_pipeline import process_website_item
from normalizers.meta_normalizer import normalize_paid_meta_row, stable_record_id


def test_sponsors_raw_normalization_cases_a_to_f():
    print("Testing sponsors_raw normalization (Cases A to F)...")

    # Case A: "sponsors_raw": "Samsung" -> ["Samsung"]
    res_a = normalize_sponsors_raw("Samsung")
    assert res_a == ["Samsung"], f"Case A failed: {res_a}"

    # Case B: "sponsors_raw": ["Samsung"] -> ["Samsung"]
    res_b = normalize_sponsors_raw(["Samsung"])
    assert res_b == ["Samsung"], f"Case B failed: {res_b}"

    # Case C: "sponsors_raw": ["Samsung", "DBS"] -> ["Samsung", "DBS"]
    res_c = normalize_sponsors_raw(["Samsung", "DBS"])
    assert res_c == ["Samsung", "DBS"], f"Case C failed: {res_c}"

    # Case D: "sponsors_raw": null -> []
    res_d = normalize_sponsors_raw(None)
    assert res_d == [], f"Case D failed: {res_d}"

    # Case E: "sponsors_raw": ["Samsung", "", null, "Samsung"] -> ["Samsung"]
    res_e = normalize_sponsors_raw(["Samsung", "", None, "Samsung"])
    assert res_e == ["Samsung"], f"Case E failed: {res_e}"

    # Case F: "sponsors_raw": "Samsung | DBS" -> ["Samsung", "DBS"]
    res_f = normalize_sponsors_raw("Samsung | DBS")
    assert res_f == ["Samsung", "DBS"], f"Case F failed: {res_f}"

    print("  sponsors_raw Cases A to F PASSED successfully!")


def test_config_date_window():
    print("Testing date window calculation...")
    w_start, w_end = get_weekly_datetime_window("2026-08-10")
    assert w_start.strftime("%Y-%m-%d") == "2026-08-03"
    assert w_end.strftime("%Y-%m-%d") == "2026-08-10"
    print("  Date window calculation PASSED")


def test_publisher_aliases():
    print("Testing publisher alias resolution...")
    assert canonical_publisher("straitstimes") == "The Straits Times"
    assert canonical_publisher("MothershipSG") == "Mothership"
    assert canonical_publisher("cna") == "CNA"
    assert canonical_publisher("AsiaOne.com") == "AsiaOne"
    assert canonical_publisher("Unknown Pub") is None
    print("  Publisher alias resolution PASSED")


def test_website_item_processing():
    print("Testing website item validation...")
    w_start, w_end = get_weekly_datetime_window("2026-08-03")

    mock_valid_item = {
        "record_id": "web_1234567890123456",
        "publisher": "CNA",
        "title": "Test Title",
        "content_text": "Sample text",
        "published_at": "2026-07-28T10:00:00+08:00",
        "content_url": "https://www.channelnewsasia.com/article/1",
        "sponsors_raw": "Samsung | DBS",
        "media_urls": ["https://images.cna.com/img1.jpg"],
    }

    rec, err = process_website_item(
        mock_valid_item, "CNA", window_start=w_start, window_end=w_end
    )
    assert err is None
    assert rec["record_id"] == "web_1234567890123456"
    assert rec["publisher"] == "CNA"
    assert rec["sponsors_raw"] == ["Samsung", "DBS"]
    assert rec["published_at"] == "2026-07-28T02:00:00.000Z"

    # Out of window test
    mock_old_item = dict(mock_valid_item)
    mock_old_item["published_at"] = "2026-07-20T10:00:00+08:00"
    rec_old, err_old = process_website_item(
        mock_old_item, "CNA", window_start=w_start, window_end=w_end
    )
    assert rec_old is None
    assert err_old == "outside_window"
    print("  Website item processing PASSED")


def test_meta_row_normalization():
    print("Testing Meta row normalization...")
    mock_meta_raw = {
        "id": "1234567890123456",
        "page_name": "AsiaOne",
        "is_active": True,
        "start_date": "2026-07-28T12:00:00Z",
        "end_date": None,
        "title": "Meta Ad Title",
        "ad": {
            "ad_archive_id": "1234567890123456",
            "page_name": "AsiaOne",
            "snapshot": {
                "page_name": "AsiaOne",
                "title": "Meta Ad Title",
                "branded_content": {"page_name": "Sponsor Brand"},
            },
        },
    }

    run_meta = {
        "apify_task_id": "BTfx84xdG8NwBy9q7",
        "apify_run_id": "test_run_123",
        "apify_dataset_id": "test_dataset_456",
        "apify_actor_id": "test_actor_789",
    }

    sp_rec, meta_rec = normalize_paid_meta_row(
        mock_meta_raw, run_meta, loaded_at="2026-08-03T15:00:00.000Z"
    )

    assert sp_rec["publisher"] == "AsiaOne"
    assert sp_rec["sponsors_raw"] == ["Sponsor Brand"]
    assert meta_rec["meta_ad_id"] == "1234567890123456"
    assert meta_rec["is_active"] is True
    assert meta_rec["record_id"].startswith("meta_")
    assert meta_rec["apify_run_id"] == "test_run_123"
    print("  Meta row normalization PASSED")


def main():
    print("\n=== Running BIM Pipeline Tests ===")
    test_sponsors_raw_normalization_cases_a_to_f()
    test_config_date_window()
    test_publisher_aliases()
    test_website_item_processing()
    test_meta_row_normalization()
    print("\nALL PIPELINE TESTS PASSED SUCCESSFULLY!\n")


if __name__ == "__main__":
    main()
