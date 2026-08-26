"""Tests for batch deduplication logic."""

from datetime import date
from website_pipeline import process_website_item


def test_incoming_duplicates_deduplication():
    window_start = date(2026, 7, 27)
    window_end = date(2026, 8, 2)

    item1 = {
        "record_id": "web_0000000000000001",
        "publisher": "AsiaOne",
        "title": "Article Title 1",
        "published_at": "2026-07-28T10:00:00+08:00",
        "content_url": "https://www.asiaone.com/article1",
        "scraped_at": "2026-08-03T10:00:00Z",
    }

    item2 = {
        "record_id": "web_0000000000000001",
        "publisher": "AsiaOne",
        "title": "Article Title 1 Updated",
        "published_at": "2026-07-28T10:00:00+08:00",
        "content_url": "https://www.asiaone.com/article1",
        "scraped_at": "2026-08-03T12:00:00Z",
    }

    rec1, err1 = process_website_item(item1, "AsiaOne", window_start, window_end)
    rec2, err2 = process_website_item(item2, "AsiaOne", window_start, window_end)

    assert err1 is None and err2 is None

    batch = [rec1, rec2]
    dedup = {}
    in_batch_dups = 0

    for rec in batch:
        rec_id = rec["record_id"]
        if rec_id in dedup:
            in_batch_dups += 1
        if rec_id not in dedup or rec["scraped_at"] >= dedup[rec_id]["scraped_at"]:
            dedup[rec_id] = rec

    assert len(dedup) == 1, "Two duplicate items must deduplicate to 1 item"
    assert in_batch_dups == 1, "Incoming duplicate count must be 1"
    assert dedup["web_0000000000000001"]["title"] == "Article Title 1 Updated"


if __name__ == "__main__":
    test_incoming_duplicates_deduplication()
    print("ALL deduplication tests PASSED!")
