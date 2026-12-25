"""
BIM Telegram Performance Metrics Tracker.

Tracks engagement metrics (views, forwards, reactions) for sponsored Telegram posts
at discrete standard checkpoints (1h, 3h, 8h, 24h, 48h) following publication.

Operates completely independently of classification and review status.
Saves observations to BigQuery `raw_ingestion.telegram_metrics`.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pipeline.database import fetch_due_metrics_posts, merge_metrics

logger = logging.getLogger("bim.tracking.telegram")

CHECKPOINTS: Dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "3h": timedelta(hours=3),
    "8h": timedelta(hours=8),
    "24h": timedelta(hours=24),
    "48h": timedelta(hours=48),
}

# Strictly defined non-overlapping tolerance windows with 45-minute grace period
# to ensure scheduled checkpoints survive transient worker restarts and deployments.
# Never capture a checkpoint prematurely (start = target).
CHECKPOINT_WINDOWS: Dict[str, Tuple[timedelta, timedelta]] = {
    "1h": (timedelta(hours=1), timedelta(hours=1, minutes=45)),       # [3,600s, 6,300s]
    "3h": (timedelta(hours=3), timedelta(hours=3, minutes=45)),       # [10,800s, 13,500s]
    "8h": (timedelta(hours=8), timedelta(hours=8, minutes=45)),       # [28,800s, 31,500s]
    "24h": (timedelta(hours=24), timedelta(hours=24, minutes=45)),    # [86,400s, 89,100s]
    "48h": (timedelta(hours=48), timedelta(hours=48, minutes=45)),    # [172,800s, 175,500s]
}
MAX_TRACKING_AGE = timedelta(hours=48, minutes=45)


def calculate_checkpoint_status(
    published_at: datetime,
    checkpoint: str,
    as_of: Optional[datetime] = None,
    tolerance_minutes: int = 45,
) -> Tuple[str, datetime]:
    """
    Computes whether a checkpoint is 'due', 'captured', 'pending', or 'missed'.
    Returns (status, target_time).
    """
    ref_time = as_of or datetime.now(timezone.utc)
    delta = CHECKPOINTS[checkpoint]
    target_time = published_at + delta

    post_age = ref_time - published_at
    win_start, win_end = CHECKPOINT_WINDOWS[checkpoint]

    if post_age < win_start:
        return "pending", target_time
    elif win_start <= post_age <= win_end:
        return "due", target_time
    else:
        return "missed", target_time


def build_metric_observation(
    record_id: str,
    native_post_id: str,
    publisher: str,
    post_url: str,
    published_at: datetime,
    checkpoint: str,
    views: Optional[int],
    forwards: Optional[int],
    reactions: Optional[int],
    comments: Optional[int] = None,
    reaction_breakdown: Optional[List[Dict[str, Any]]] = None,
    captured_at: Optional[datetime] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    """Constructs a single checkpoint observation record conforming to BigQuery raw_ingestion.telegram_metrics schema."""
    cap_time = captured_at or datetime.now(timezone.utc)
    obs_id = str(uuid.uuid4())

    calc_status, target_dt = calculate_checkpoint_status(published_at, checkpoint, as_of=cap_time)
    if status:
        final_status = status
    elif calc_status == "due":
        final_status = "captured"
    else:
        final_status = calc_status
    post_age_secs = int(max(0, (cap_time - published_at).total_seconds()))
    hours_elapsed = max(0.1, post_age_secs / 3600.0)
    velocity = round(views / hours_elapsed, 2) if (views is not None and final_status == "captured") else None

    # Never store engagement metrics for missed or non-captured checkpoints
    obs_views = views if final_status == "captured" else None
    obs_forwards = forwards if final_status == "captured" else None
    obs_reactions = reactions if final_status == "captured" else None
    obs_comments = comments if final_status == "captured" else None

    # Parse channel and message_id
    channel = "unknown"
    message_id = 0
    if ":" in native_post_id:
        p = native_post_id.split(":")
        channel = p[0]
        try:
            message_id = int(p[1])
        except Exception:
            pass
    elif "_" in record_id:
        p = record_id.split("_")
        channel = p[-2] if len(p) >= 2 else "unknown"
        try:
            message_id = int(p[-1])
        except Exception:
            pass

    norm_channel = channel.lower().replace("@", "")
    norm_post_id = record_id if record_id.startswith("tg_") else f"tg_{norm_channel}_{message_id}"

    return {
        "record_id": f"metrics_{norm_channel}_{message_id}_{checkpoint}",
        "observation_id": obs_id,
        "metric_id": f"{record_id}_{checkpoint}",
        "post_id": norm_post_id,
        "native_post_id": native_post_id,
        "channel": norm_channel,
        "message_id": message_id,
        "publisher": publisher,
        "platform": "telegram",
        "post_url": post_url,
        "checkpoint_interval": checkpoint,
        "checkpoint": checkpoint,
        "target_time": target_dt.astimezone(timezone.utc).isoformat(),
        "captured_at": cap_time.astimezone(timezone.utc).isoformat(),
        "post_age_seconds": post_age_secs,
        "views": obs_views,
        "forwards": obs_forwards,
        "reactions": obs_reactions,
        "comments": obs_comments,
        "reaction_breakdown": reaction_breakdown or [],
        "status": final_status,
        "checkpoint_status": final_status,
        "view_velocity_per_hour": velocity,
    }


def track_metrics_for_posts(
    sponsored_posts: List[Dict[str, Any]],
    as_of: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """
    Generates observation records strictly for valid due checkpoints of sponsored Telegram posts.
    Never assigns one current observation to multiple elapsed checkpoints.
    Ceases scheduled tracking after 48 hours (post age > 52 hours).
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

        post_age = ref_time - dt
        if post_age > MAX_TRACKING_AGE:
            logger.debug(f"Post {post.get('record_id')} age {post_age} > 52h; skipping metrics capture.")
            continue

        m = post.get("metrics") or {}
        raw_views = post.get("views") if post.get("views") is not None else m.get("views")
        raw_forwards = post.get("forwards") if post.get("forwards") is not None else m.get("forwards")
        raw_reactions = post.get("reactions") if post.get("reactions") is not None else m.get("reactions")
        raw_comments = post.get("comments") if post.get("comments") is not None else m.get("comments")

        views = int(raw_views) if raw_views is not None else None
        forwards = int(raw_forwards) if raw_forwards is not None else None
        reactions = int(raw_reactions) if raw_reactions is not None else None
        comments = int(raw_comments) if raw_comments is not None else None

        for cp in ["1h", "3h", "8h", "24h", "48h"]:
            win_start, win_end = CHECKPOINT_WINDOWS[cp]
            if win_start <= post_age <= win_end:
                obs = build_metric_observation(
                    record_id=post["record_id"],
                    native_post_id=post.get("native_post_id") or post.get("source_post_id") or "",
                    publisher=post.get("publisher", "Unknown"),
                    post_url=post.get("content_url") or post.get("native_url") or post.get("post_url") or "",
                    published_at=dt,
                    checkpoint=cp,
                    views=views,
                    forwards=forwards,
                    reactions=reactions,
                    comments=comments,
                    captured_at=ref_time,
                    status="captured",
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


def track_telegram_metrics(
    as_of: Optional[datetime] = None,
    save: bool = True,
    posts: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Tracks metrics for all due Telegram posts and merges into BigQuery."""
    due_posts = posts or fetch_due_metrics_posts(as_of=as_of)
    logger.info(f"Tracking metrics for {len(due_posts)} Telegram posts (as_of: {as_of or 'NOW'})...")

    observations = track_metrics_for_posts(due_posts, as_of=as_of)

    if save and observations:
        merge_metrics(observations)

    return observations
