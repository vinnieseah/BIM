"""
BIM Telegram Performance Metrics Tracker.

Tracks engagement metrics (views, forwards, reactions) for sponsored Telegram posts
at discrete standard checkpoints (1h, 3h, 8h, 24h, 48h) following publication.

Operates completely independently of classification and review status.
Saves observations to BigQuery `raw_ingestion.telegram_metrics`.
"""
from __future__ import annotations

import asyncio
import logging
import re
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

# Strictly defined non-overlapping tolerance windows with max 15-minute grace period.
# Never capture a checkpoint prematurely (start = target).
CHECKPOINT_WINDOWS: Dict[str, Tuple[timedelta, timedelta]] = {
    "1h": (timedelta(hours=1), timedelta(hours=1, minutes=15)),       # [3,600s, 4,500s]
    "3h": (timedelta(hours=3), timedelta(hours=3, minutes=15)),       # [10,800s, 11,700s]
    "8h": (timedelta(hours=8), timedelta(hours=8, minutes=15)),       # [28,800s, 29,700s]
    "24h": (timedelta(hours=24), timedelta(hours=24, minutes=15)),    # [86,400s, 87,300s]
    "48h": (timedelta(hours=48), timedelta(hours=48, minutes=15)),    # [172,800s, 173,700s]
}
MAX_TRACKING_AGE = timedelta(hours=48, minutes=15)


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
    obs_breakdown = reaction_breakdown if final_status == "captured" else []

    # Parse channel and message_id
    channel = "unknown"
    message_id = 0
    if ":" in native_post_id:
        p = native_post_id.split(":")
        channel = p[0].lower().replace("@", "").strip()
        try:
            message_id = int(p[1])
        except Exception:
            pass
    elif "_" in record_id:
        p = record_id.split("_")
        channel = (p[-2] if len(p) >= 2 else "unknown").lower().replace("@", "").strip()
        try:
            message_id = int(p[-1])
        except Exception:
            pass

    return {
        "record_id": f"metrics_{channel}_{message_id}_{checkpoint}",
        "observation_id": obs_id,
        "metric_id": f"{record_id}_{checkpoint}",
        "post_id": f"tg_{channel}_{message_id}",
        "native_post_id": native_post_id,
        "channel": channel,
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
        "reaction_breakdown": obs_breakdown or [],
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
        reaction_breakdown = post.get("reaction_breakdown") or m.get("reaction_breakdown") or []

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
                    reaction_breakdown=reaction_breakdown,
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


async def fetch_live_telegram_metrics_batch(
    channel_messages: Dict[str, List[int]],
) -> Dict[Tuple[str, int], Dict[str, Any]]:
    """
    Fetches live views, forwards, and emoji reactions directly from Telegram MTProto API
    via Telethon for a dictionary of {channel_username: [message_id_1, message_id_2, ...]}.
    Returns {(channel, message_id): {"views": int, "forwards": int, "reactions": int, "reaction_breakdown": list}}.
    """
    if not channel_messages:
        return {}

    from pipeline import config
    from pipeline.ingestion.telegram import TelegramIngestionClient

    if not (config.TELEGRAM_API_ID and config.TELEGRAM_API_HASH):
        logger.warning("Telegram MTProto API credentials not configured. Skipping live metric retrieval.")
        return {}

    client_wrapper = TelegramIngestionClient(
        api_id=config.TELEGRAM_API_ID,
        api_hash=config.TELEGRAM_API_HASH,
        session_name="bim_telegram_session",
    )

    results: Dict[Tuple[str, int], Dict[str, Any]] = {}
    try:
        client = await client_wrapper.get_client()
        if not await client.is_user_authorized():
            logger.warning("Telethon client not authorized for live metric tracking.")
            return {}

        for ch, msg_ids in channel_messages.items():
            if not msg_ids:
                continue
            try:
                entity = await client.get_entity(ch)
                msgs = await client.get_messages(entity, ids=msg_ids)
                if not isinstance(msgs, list):
                    msgs = [msgs] if msgs else []

                for m in msgs:
                    if not m:
                        continue
                    v = getattr(m, "views", 0) or 0
                    f = getattr(m, "forwards", 0) or 0
                    rx_breakdown = []
                    if getattr(m, "reactions", None) and getattr(m.reactions, "results", None):
                        for res in m.reactions.results:
                            em = getattr(res.reaction, "emoticon", None) or "other"
                            cnt = getattr(res, "count", 0) or 0
                            rx_breakdown.append({"emoji": str(em), "count": int(cnt)})
                    total_rx = sum(x["count"] for x in rx_breakdown)

                    results[(ch.lower(), m.id)] = {
                        "views": v,
                        "forwards": f,
                        "reactions": total_rx,
                        "reaction_breakdown": rx_breakdown,
                    }
            except Exception as e:
                logger.warning(f"Failed to fetch live Telethon metrics for channel {ch}: {e}")
    finally:
        await client_wrapper.disconnect()

    return results


def track_telegram_metrics(
    as_of: Optional[datetime] = None,
    save: bool = True,
    posts: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Tracks metrics for all due Telegram posts and merges into BigQuery."""
    ref_time = as_of or datetime.now(timezone.utc)
    due_posts = posts if posts is not None else fetch_due_metrics_posts(as_of=ref_time)
    logger.info(f"Tracking metrics for {len(due_posts)} candidate Telegram posts (as_of: {ref_time.isoformat()})...")

    # If posts already have live metrics (e.g., in unit tests or pre-populated fixtures), evaluate them directly
    has_pre_populated_metrics = any(
        p.get("views") is not None or (p.get("metrics") and p["metrics"].get("views") is not None)
        for p in due_posts
    )

    if not has_pre_populated_metrics and due_posts:
        posts_with_due_checkpoints = []
        channel_to_ids: Dict[str, List[int]] = {}

        for p in due_posts:
            pub_at = p.get("published_at")
            if isinstance(pub_at, str):
                dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00"))
            elif isinstance(pub_at, datetime):
                dt = pub_at
            else:
                continue

            post_age = ref_time - dt
            is_due = False
            for cp, (win_start, win_end) in CHECKPOINT_WINDOWS.items():
                if win_start <= post_age <= win_end:
                    is_due = True
                    break

            if is_due:
                ch = str(p.get("channel") or "").lower().replace("@", "").strip()
                mid = p.get("message_id")
                if not ch or not mid:
                    url = str(p.get("content_url") or p.get("native_url") or p.get("post_url") or "")
                    m = re.search(r"t\.me/([^/]+)/(\d+)", url)
                    if m:
                        ch = m.group(1).lower().replace("@", "").strip()
                        mid = int(m.group(2))
                        p["channel"] = ch
                        p["message_id"] = mid

                if ch and mid:
                    posts_with_due_checkpoints.append(p)
                    if ch not in channel_to_ids:
                        channel_to_ids[ch] = []
                    channel_to_ids[ch].append(int(mid))

        if channel_to_ids:
            logger.info(
                f"Fetching live Telethon metrics for {sum(len(ids) for ids in channel_to_ids.values())} "
                f"messages across {len(channel_to_ids)} channels..."
            )
            try:
                live_metrics_map = asyncio.run(fetch_live_telegram_metrics_batch(channel_to_ids))
                for p in posts_with_due_checkpoints:
                    ch = str(p.get("channel") or "").lower().strip()
                    mid = int(p.get("message_id") or 0)
                    m_data = live_metrics_map.get((ch, mid))
                    if m_data:
                        p["views"] = m_data["views"]
                        p["forwards"] = m_data["forwards"]
                        p["reactions"] = m_data["reactions"]
                        p["reaction_breakdown"] = m_data["reaction_breakdown"]
            except Exception as exc:
                logger.warning(f"Error during live Telethon metric batch retrieval: {exc}")

    observations = track_metrics_for_posts(due_posts, as_of=ref_time)

    if save and observations:
        merge_metrics(observations)

    return observations
