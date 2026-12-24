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


@pytest.mark.asyncio
async def test_fetch_live_telegram_metrics_batch_mock(monkeypatch):
    from pipeline.tracking.telegram import fetch_live_telegram_metrics_batch

    class MockMessage:
        def __init__(self, mid, views, forwards, reactions_results):
            self.id = mid
            self.views = views
            self.forwards = forwards
            self.reactions = type("Obj", (), {"results": reactions_results})() if reactions_results else None

    class MockResult:
        def __init__(self, emoticon, count):
            self.reaction = type("Rx", (), {"emoticon": emoticon})()
            self.count = count

    class MockClient:
        async def is_user_authorized(self):
            return True

        async def get_entity(self, ch):
            return ch

        async def get_messages(self, entity, ids):
            return [
                MockMessage(101, 1200, 5, [MockResult("👍", 10), MockResult("🔥", 4)]),
                MockMessage(102, 3400, 12, [MockResult("❤️", 8)]),
            ]

        async def disconnect(self):
            pass

    class MockWrapper:
        def __init__(self, **kwargs):
            self.mock_client = MockClient()

        async def get_client(self):
            return self.mock_client

        async def disconnect(self):
            pass

    monkeypatch.setattr("pipeline.ingestion.telegram.TelegramIngestionClient", MockWrapper)
    monkeypatch.setattr("pipeline.config.TELEGRAM_API_ID", 12345)
    monkeypatch.setattr("pipeline.config.TELEGRAM_API_HASH", "mock_hash")

    res = await fetch_live_telegram_metrics_batch({"mothershipsg": [101, 102]})
    assert ("mothershipsg", 101) in res
    assert res[("mothershipsg", 101)]["views"] == 1200
    assert res[("mothershipsg", 101)]["forwards"] == 5
    assert res[("mothershipsg", 101)]["reactions"] == 14
    assert len(res[("mothershipsg", 101)]["reaction_breakdown"]) == 2
    assert ("mothershipsg", 102) in res
    assert res[("mothershipsg", 102)]["views"] == 3400


def test_no_premature_or_retroactive_checkpoint_labeling():
    """Verifies that a post observed at 3h is NEVER labeled as 1h, and post at 8h is NEVER labeled as 3h."""
    pub_at = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    post = {
        "record_id": "tg_mothershipsg_200",
        "native_post_id": "mothershipsg:200",
        "publisher": "Mothership",
        "content_url": "https://t.me/mothershipsg/200",
        "published_at": pub_at.isoformat(),
        "views": 8000,
        "forwards": 20,
        "reactions": 10,
    }

    # At 3h + 10m: Only 3h is captured; 1h is NOT captured retroactively
    as_of_3h = pub_at + timedelta(hours=3, minutes=10)
    obs_3h = track_metrics_for_posts([post], as_of=as_of_3h)
    assert len(obs_3h) == 1
    assert obs_3h[0]["checkpoint"] == "3h"
    assert obs_3h[0]["status"] == "captured"
    assert obs_3h[0]["post_age_seconds"] == int((as_of_3h - pub_at).total_seconds())

    # At 2h: 1h grace is over (max 1h15m), 3h not yet due (min 3h) -> 0 checkpoints captured
    as_of_2h = pub_at + timedelta(hours=2)
    obs_2h = track_metrics_for_posts([post], as_of=as_of_2h)
    assert len(obs_2h) == 0


def test_metric_observation_duplicate_prevention_key():
    """Verifies deterministic record_id generation for idempotency and duplicate prevention."""
    pub_at = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    obs1 = build_metric_observation(
        record_id="tg_vulcanpost_9993",
        native_post_id="vulcanpost:9993",
        publisher="Vulcan Post",
        post_url="https://t.me/vulcanpost/9993",
        published_at=pub_at,
        checkpoint="1h",
        views=150,
        forwards=2,
        reactions=1,
        captured_at=pub_at + timedelta(hours=1, minutes=2),
    )
    obs2 = build_metric_observation(
        record_id="tg_vulcanpost_9993",
        native_post_id="vulcanpost:9993",
        publisher="Vulcan Post",
        post_url="https://t.me/vulcanpost/9993",
        published_at=pub_at,
        checkpoint="1h",
        views=155,
        forwards=2,
        reactions=1,
        captured_at=pub_at + timedelta(hours=1, minutes=10),
    )
    # Record IDs match, ensuring BigQuery MERGE updates the existing checkpoint observation
    assert obs1["record_id"] == "metrics_vulcanpost_9993_1h"
    assert obs2["record_id"] == "metrics_vulcanpost_9993_1h"
    assert obs1["record_id"] == obs2["record_id"]



