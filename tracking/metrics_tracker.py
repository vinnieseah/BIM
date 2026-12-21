"""
BIM Telegram Performance Metrics Tracker.

Tracks engagement metrics (views, forwards, reactions) for sponsored Telegram posts
at discrete standard checkpoints (1h, 3h, 8h, 24h, 48h) following publication.

Operates completely independently of classification and review status.
Saves observations to BigQuery `branded_content.sponsored_post_metrics`.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("bim.tracking.metrics_tracker")

CHECKPOINTS: Dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "3h": timedelta(hours=3),
    "8h": timedelta(hours=8),
    "24h": timedelta(hours=24),
    "48h": timedelta(hours=48),
}


def calculate_checkpoint_status(
    published_at: datetime,
    checkpoint: str,
    as_of: Optional[datetime] = None,
    tolerance_minutes: int = 45,
) -> Tuple[str, datetime]:
    """
    Computes whether a checkpoint is 'due', 'captured', 'pending', or 'expired'.
    Returns (status, target_time).
    """
    ref_time = as_of or datetime.now(timezone.utc)
    delta = CHECKPOINTS[checkpoint]
    target_time = published_at + delta

    diff = ref_time - target_time
    tolerance = timedelta(minutes=tolerance_minutes)

    if diff < -tolerance:
        return "pending", target_time
    elif abs(diff) <= tolerance:
        return "due", target_time
    elif diff > tolerance:
        return "captured", target_time
    else:
        return "pending", target_time


def build_metric_observation(
    record_id: str,
    native_post_id: str,
    publisher: str,
    post_url: str,
    published_at: datetime,
    checkpoint: str,
    views: int,
    forwards: int,
    reactions: int,
    captured_at: Optional[datetime] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    """Constructs a single checkpoint observation record for BigQuery."""
    cap_time = captured_at or datetime.now(timezone.utc)
    metric_id = f"{record_id}_{checkpoint}"

    calc_status, target_dt = calculate_checkpoint_status(published_at, checkpoint, as_of=cap_time)

    return {
        "metric_id": metric_id,
        "record_id": record_id,
        "native_post_id": native_post_id,
        "publisher": publisher,
        "platform": "telegram",
        "post_url": post_url,
        "published_at": published_at.astimezone(timezone.utc).isoformat(),
        "checkpoint": checkpoint,
        "target_time": target_dt.astimezone(timezone.utc).isoformat(),
        "captured_at": cap_time.astimezone(timezone.utc).isoformat(),
        "views": views,
        "forwards": forwards,
        "reactions": reactions,
        "checkpoint_status": status or calc_status,
    }


def track_metrics_for_posts(
    sponsored_posts: List[Dict[str, Any]],
    as_of: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """
    Generates observation records across all checkpoints for a list of sponsored Telegram posts.
    """
    ref_time = as_of or datetime.now(timezone.utc)
    observations: List[Dict[str, Any]] = []

    for post in sponsored_posts:
        pub_at = post.get("published_at")
        if isinstance(pub_at, str):
            dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00"))
        elif isinstance(pub_at, datetime):
            dt = pub_at
        else:
            dt = datetime.now(timezone.utc)

        m = post.get("metrics") or {}
        views = int(m.get("views") or post.get("views") or 0)
        forwards = int(m.get("forwards") or post.get("forwards") or 0)
        reactions = int(m.get("reactions") or post.get("reactions") or 0)

        for cp in ["1h", "3h", "8h", "24h", "48h"]:
            obs = build_metric_observation(
                record_id=post["record_id"],
                native_post_id=post.get("native_post_id") or post.get("source_post_id") or "",
                publisher=post["publisher"],
                post_url=post.get("content_url") or post.get("native_url") or post.get("post_url") or "",
                published_at=dt,
                checkpoint=cp,
                views=views,
                forwards=forwards,
                reactions=reactions,
                captured_at=ref_time,
            )
            observations.append(obs)

    return observations


def evaluate_telegram_post_metrics(
    post: Dict[str, Any],
    current_metrics: Optional[Dict[str, Any]] = None,
    as_of: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Evaluates checkpoint metrics for a single sponsored Telegram post."""
    post_copy = dict(post)
    if current_metrics:
        post_copy["metrics"] = current_metrics
    return track_metrics_for_posts([post_copy], as_of=as_of)
