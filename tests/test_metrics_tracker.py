"""Unit tests for Telegram performance metrics tracking and checkpoint calculations."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import pytest
from pipeline.tracking.telegram import (
    calculate_checkpoint_status,
    build_metric_observation,
    track_metrics_for_posts,
)


def test_checkpoint_status_transitions():
    pub_at = datetime(2026, 12, 15, 0, 0, 0, tzinfo=timezone.utc)

    # 10 mins after pub -> 1h checkpoint target is 01:00 (50 mins away > 45m tolerance) -> pending
    as_of_10m = pub_at + timedelta(minutes=10)
    status_1h, target_1h = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_10m, tolerance_minutes=45)
    assert status_1h == "pending"
    assert target_1h == pub_at + timedelta(hours=1)

    # 60 mins after pub -> exactly at target -> due
    as_of_60m = pub_at + timedelta(minutes=60)
    status_1h_due, _ = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_60m, tolerance_minutes=45)
    assert status_1h_due == "due"

    # 3 hours after pub -> 1h is well past tolerance -> captured
    as_of_3h = pub_at + timedelta(hours=3)
    status_1h_past, _ = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_3h, tolerance_minutes=45)
    assert status_1h_past == "captured"


def test_build_metric_observation():
    pub_at = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    obs = build_metric_observation(
        record_id="tg_mothershipsg_12345",
        native_post_id="mothershipsg:12345",
        publisher="Mothership",
        post_url="https://t.me/mothershipsg/12345",
        published_at=pub_at,
        checkpoint="24h",
        views=15200,
        forwards=42,
        reactions=18,
        captured_at=pub_at + timedelta(hours=25),
    )
    assert obs["metric_id"] == "tg_mothershipsg_12345_24h"
    assert obs["checkpoint"] == "24h"
    assert obs["views"] == 15200
    assert obs["forwards"] == 42
    assert obs["reactions"] == 18
    assert obs["checkpoint_status"] in ("due", "captured")


def test_track_metrics_for_posts():
    pub_at = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    posts = [
        {
            "record_id": "tg_mothershipsg_100",
            "native_post_id": "mothershipsg:100",
            "publisher": "Mothership",
            "content_url": "https://t.me/mothershipsg/100",
            "published_at": pub_at.isoformat(),
            "views": 5000,
            "forwards": 10,
            "reactions": 5,
        }
    ]
    as_of = pub_at + timedelta(hours=50)
    observations = track_metrics_for_posts(posts, as_of=as_of)
    assert len(observations) == 5  # 1h, 3h, 8h, 24h, 48h
    checkpoints = [o["checkpoint"] for o in observations]
    assert checkpoints == ["1h", "3h", "8h", "24h", "48h"]
    assert all(o["checkpoint_status"] in ("due", "captured") for o in observations)
