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

    # 10 mins after pub -> 1h checkpoint target is 01:00 (50 mins away > 15m tolerance) -> pending
    as_of_10m = pub_at + timedelta(minutes=10)
    status_1h, target_1h = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_10m)
    assert status_1h == "pending"
    assert target_1h == pub_at + timedelta(hours=1)

    # 60 mins after pub -> exactly at target -> due
    as_of_60m = pub_at + timedelta(minutes=60)
    status_1h_due, _ = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_60m)
    assert status_1h_due == "due"

    # 70 mins after pub -> within 15-min grace period -> due
    as_of_70m = pub_at + timedelta(minutes=70)
    status_1h_grace, _ = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_70m)
    assert status_1h_grace == "due"

    # 3 hours after pub -> 1h is well past tolerance -> missed
    as_of_3h = pub_at + timedelta(hours=3)
    status_1h_past, _ = calculate_checkpoint_status(pub_at, "1h", as_of=as_of_3h)
    assert status_1h_past == "missed"


def test_build_metric_observation():
    pub_at = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    # Captured at 24h + 5m (within 15m grace period)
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
        captured_at=pub_at + timedelta(hours=24, minutes=5),
    )
    assert obs["metric_id"] == "tg_mothershipsg_12345_24h"
    assert obs["checkpoint"] == "24h"
    assert obs["views"] == 15200
    assert obs["forwards"] == 42
    assert obs["reactions"] == 18
    assert obs["status"] == "captured"


def test_track_metrics_for_posts_due_window():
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
    # At 1h + 5m, only the 1h checkpoint is due and captured
    as_of_1h = pub_at + timedelta(hours=1, minutes=5)
    observations = track_metrics_for_posts(posts, as_of=as_of_1h)
    assert len(observations) == 1
    assert observations[0]["checkpoint"] == "1h"
    assert observations[0]["status"] == "captured"
    assert observations[0]["views"] == 5000

    # At 50h, past MAX_TRACKING_AGE (48h 15m), so no checkpoints are tracked
    as_of_50h = pub_at + timedelta(hours=50)
    obs_expired = track_metrics_for_posts(posts, as_of=as_of_50h)
    assert len(obs_expired) == 0

    # Premature observation (e.g. 30m after publication, before 1h checkpoint)
    as_of_premature = pub_at + timedelta(minutes=30)
    obs_premature = track_metrics_for_posts(posts, as_of=as_of_premature)
    assert len(obs_premature) == 0

