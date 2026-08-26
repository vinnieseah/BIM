"""Tests for stable Meta identity calculation."""

from normalizers.meta_normalizer import normalize_paid_meta_row


def test_stable_meta_identity():
    mock_raw_ad = {
        "id": "100200300400500",
        "page_name": "AsiaOne",
        "is_active": True,
        "start_date": "2026-07-28T12:00:00Z",
        "ad": {
            "ad_archive_id": "100200300400500",
            "page_name": "AsiaOne",
            "snapshot": {
                "page_name": "AsiaOne",
                "title": "Ad Title",
                "branded_content": {"page_name": "Sponsor Name"},
            },
        },
    }

    run_meta_1 = {
        "apify_task_id": "BTfx84xdG8NwBy9q7",
        "apify_run_id": "run_001",
        "apify_dataset_id": "ds_001",
        "apify_actor_id": "actor_001",
    }

    run_meta_2 = {
        "apify_task_id": "BTfx84xdG8NwBy9q7",
        "apify_run_id": "run_002",
        "apify_dataset_id": "ds_002",
        "apify_actor_id": "actor_001",
    }

    sp1, meta1 = normalize_paid_meta_row(mock_raw_ad, run_meta_1, "2026-08-03T12:00:00Z")
    sp2, meta2 = normalize_paid_meta_row(mock_raw_ad, run_meta_2, "2026-08-10T12:00:00Z")

    assert meta1["record_id"] == meta2["record_id"], "record_id must remain identical across runs"
    assert meta1["record_id"].startswith("meta_")
    assert not meta1["record_id"].startswith("meta_ads_")
    assert sp1["record_id"] == sp2["record_id"]


if __name__ == "__main__":
    test_stable_meta_identity()
    print("ALL Meta identity tests PASSED!")
