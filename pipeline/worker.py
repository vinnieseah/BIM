"""
BIM Persistent Telegram Ingestion and Real-Time Checkpoint Tracking Worker.

Runs 24/7 on the dedicated GCE Linux VM (bim-monitoring-worker) in asia-southeast1.
Features:
- Native MTProto persistent connection via Telethon StringSession.
- Real-time event-driven discovery across all 9 canonical Singapore news publishers.
- Deterministic sponsorship detection and canonical article linking.
- Automated classification against branded_content.dictionary.
- Non-polling precise checkpoint scheduling for 1h, 3h, 8h, 24h, 48h observations.
- Automatic recovery, backfill capability, and structured operations logging.
"""
from __future__ import annotations

import sys
import os

# Ensure repository root is on sys.path
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import argparse
import asyncio
import logging
import re
import signal
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError, UserAlreadyParticipantError
from telethon.sessions import StringSession
from telethon.tl.functions.channels import GetParticipantRequest, JoinChannelRequest
from telethon.tl.types import (
    Channel,
    MessageEntityTextUrl,
    MessageEntityUrl,
    PeerChannel,
)

from pipeline import config
from pipeline.classifier.classify import classify_record, load_dictionary
from pipeline.database import (
    get_bigquery_client,
    log_operation_event,
    merge_metrics,
    merge_raw_telegram_posts,
    merge_sponsors,
)
from pipeline.ingestion.sponsor_detection import detect_sponsorship, enrich_from_known_articles
from pipeline.normalize import deterministic_telegram_record_id, normalize_publisher
from pipeline.tracking.telegram import CHECKPOINTS, CHECKPOINT_WINDOWS, build_metric_observation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("bim.worker")

# 9 Canonical Singapore News Publishers & Immutable Channel IDs
TELEGRAM_CHANNEL_IDS: Dict[str, int] = config.TELEGRAM_CHANNEL_IDS
TELEGRAM_ID_TO_PUBLISHER: Dict[int, str] = config.TELEGRAM_ID_TO_PUBLISHER

# Website domain to publisher mapping for article cross-linking
WEBSITE_DOMAINS: Dict[str, str] = {
    "asiaone.com": "AsiaOne",
    "mothership.sg": "Mothership",
    "cna.asia": "CNA",
    "channelnewsasia.com": "CNA",
    "straitstimes.com": "The Straits Times",
    "businesstimes.com.sg": "The Business Times",
    "mustsharenews.com": "MustShareNews",
    "ricemedia.co": "RICE Media",
    "vulcanpost.com": "Vulcan Post",
    "8days.sg": "8days",
}

# Global priority queue for non-polling checkpoints: (target_timestamp, payload_dict)
CHECKPOINT_QUEUE: asyncio.PriorityQueue = asyncio.PriorityQueue()
RUNNING: bool = True
ACTIVE_CHECKPOINT_KEYS: Set[str] = set()


def acquire_instance_lock() -> Any:
    """Acquires an exclusive OS file lock to guarantee exactly one worker instance runs."""
    lock_path = "/tmp/bim_worker.lock" if os.name == "posix" else os.path.join(os.environ.get("TEMP", "C:\\Temp"), "bim_worker.lock")
    try:
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        f = open(lock_path, "w")
        if os.name == "posix":
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        f.write(f"{os.getpid()}\n")
        f.flush()
        return f
    except (BlockingIOError, PermissionError, OSError):
        logger.warning(f"Another instance of bim-telegram-worker is already running (locked {lock_path}). Exiting.")
        sys.exit(0)


def resolve_credentials() -> Tuple[int, str, str]:
    """Loads Telegram credentials from environment or Google Secret Manager."""
    api_id_str = os.environ.get("TELEGRAM_API_ID") or os.environ.get("BIM_TELEGRAM_API_ID")
    api_hash = os.environ.get("TELEGRAM_API_HASH") or os.environ.get("BIM_TELEGRAM_API_HASH")
    session_str = os.environ.get("TELEGRAM_SESSION_STRING") or os.environ.get("BIM_TELEGRAM_SESSION_STRING")

    if not api_id_str or not api_hash or not session_str:
        try:
            from google.cloud import secretmanager
            client = secretmanager.SecretManagerServiceClient()
            project = config.GCP_PROJECT

            def get_secret(name: str) -> str:
                path = f"projects/{project}/secrets/{name}/versions/latest"
                resp = client.access_secret_version(name=path)
                return resp.payload.data.decode("UTF-8").strip()

            if not api_id_str:
                api_id_str = get_secret("BIM_TELEGRAM_API_ID")
            if not api_hash:
                api_hash = get_secret("BIM_TELEGRAM_API_HASH")
            if not session_str:
                session_str = get_secret("BIM_TELEGRAM_SESSION_STRING")
        except Exception as e:
            logger.warning(f"Could not load credentials from Secret Manager: {e}")

    api_id = int(api_id_str) if api_id_str else config.TELEGRAM_API_ID
    api_hash = api_hash or config.TELEGRAM_API_HASH
    session_str = session_str or config.TELEGRAM_SESSION_STRING
    return api_id, api_hash, session_str


def extract_destination_urls(message: Any) -> List[str]:
    """Extracts all explicit outbound destination URLs from message text and entities."""
    urls: Set[str] = set()
    text = message.message or message.raw_text or ""

    if message.entities:
        for ent in message.entities:
            if isinstance(ent, MessageEntityTextUrl) and ent.url:
                urls.add(ent.url.strip())
            elif isinstance(ent, MessageEntityUrl):
                cand = text[ent.offset: ent.offset + ent.length].strip()
                if cand.startswith("http://") or cand.startswith("https://"):
                    urls.add(cand)

    for match in re.findall(r"https?://[^\s<>\"')]+", text):
        urls.add(match.strip())

    return list(urls)


def extract_reactions(message: Any) -> Tuple[int, List[Dict[str, Any]]]:
    """Extracts total reactions count and emoji breakdown from Telethon Message."""
    total = 0
    breakdown: List[Dict[str, Any]] = []

    if getattr(message, "reactions", None) and getattr(message.reactions, "results", None):
        for r in message.reactions.results:
            emoji = getattr(r.reaction, "emoticon", None) or str(r.reaction)
            count = int(getattr(r, "count", 0))
            total += count
            breakdown.append({"emoji": emoji, "count": count})

    return total, breakdown


_ARTICLE_URL_MAP: Optional[Dict[str, Dict[str, Any]]] = None


def get_article_url_map() -> Dict[str, Dict[str, Any]]:
    """Pre-loads or returns cached mapping of lowercase content_url -> article metadata for fast O(1) linking."""
    global _ARTICLE_URL_MAP
    if _ARTICLE_URL_MAP is None:
        try:
            from google.cloud import bigquery
            bq = get_bigquery_client(location="asia-southeast1")
            query = f"SELECT record_id, content_url, sponsors_raw FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` WHERE deleted_at IS NULL"
            _ARTICLE_URL_MAP = {}
            for row in bq.query(query).result():
                if row.content_url:
                    raw_u = str(row.content_url).strip().lower()
                    clean = raw_u.rstrip("/")
                    item = {
                        "record_id": str(row.record_id),
                        "sponsors_raw": list(row.sponsors_raw or []),
                    }
                    _ARTICLE_URL_MAP[clean] = item
                    _ARTICLE_URL_MAP[raw_u] = item
            logger.info(f"Pre-loaded article URL map with {len(_ARTICLE_URL_MAP)} entries.")
        except Exception as e:
            logger.warning(f"Failed to pre-load article URL map: {e}")
            _ARTICLE_URL_MAP = {}
    return _ARTICLE_URL_MAP


def link_website_articles(destination_urls: List[str]) -> Tuple[List[str], List[str]]:
    """Resolves destination URLs against known website publisher articles using O(1) in-memory index.
    Returns (linked_article_ids, linked_sponsors).
    """
    if not destination_urls:
        return [], []

    url_map = get_article_url_map()
    linked_ids: List[str] = []
    linked_sponsors: List[str] = []

    for u in destination_urls:
        try:
            clean = u.strip().lower().rstrip("/")
            if clean in url_map:
                art = url_map[clean]
                linked_ids.append(art["record_id"])
                for sp in art["sponsors_raw"]:
                    if sp not in linked_sponsors:
                        linked_sponsors.append(sp)
            p = urllib.parse.urlsplit(u)
            base = f"{p.scheme}://{p.netloc}{p.path}".lower().rstrip("/")
            if base in url_map:
                art = url_map[base]
                linked_ids.append(art["record_id"])
                for sp in art["sponsors_raw"]:
                    if sp not in linked_sponsors:
                        linked_sponsors.append(sp)
        except Exception:
            pass

    return list(set(linked_ids)), linked_sponsors


async def process_telegram_message(
    message: Any,
    client: TelegramClient,
    dictionary: Any,
    channel_entity: Optional[Any] = None,
    save: bool = True,
    discovery_method: str = "mtproto_realtime",
) -> Optional[Dict[str, Any]]:
    """Processes a single Telethon message for ingestion, sponsorship detection, and classification."""
    if not message or not getattr(message, "id", None):
        return None

    # Resolve channel and publisher
    peer = message.peer_id
    raw_channel_id = getattr(peer, "channel_id", None)
    if not raw_channel_id and hasattr(message, "chat_id"):
        raw_channel_id = abs(message.chat_id)
        if str(raw_channel_id).startswith("100"):
            raw_channel_id = int(str(raw_channel_id)[3:])

    publisher = TELEGRAM_ID_TO_PUBLISHER.get(raw_channel_id)
    channel_username = None

    if channel_entity:
        channel_username = getattr(channel_entity, "username", None)
    if not channel_username:
        for uname, cid in TELEGRAM_CHANNEL_IDS.items():
            if cid == raw_channel_id:
                channel_username = uname
                break
    if not channel_username:
        channel_username = getattr(getattr(message, "chat", None), "username", None) or f"channel_{raw_channel_id}"

    if not publisher:
        publisher = config.CONFIGURED_TELEGRAM_CHANNELS.get(channel_username) or channel_username
    publisher = normalize_publisher(publisher) or publisher

    message_id = int(message.id)
    pub_at = message.date.astimezone(timezone.utc) if message.date else datetime.now(timezone.utc)
    discovery_delay_seconds = max(0.0, round((datetime.now(timezone.utc) - pub_at).total_seconds(), 1))
    text = message.message or message.raw_text or ""
    post_id = f"tg_{channel_username.lower()}_{message_id}"
    post_url = f"https://t.me/{channel_username}/{message_id}"

    logger.info(
        f"[{discovery_method.upper()}] Message {message_id} on @{channel_username} ({publisher}) "
        f"- Discovery delay: {discovery_delay_seconds}s"
    )

    # Extract destination URLs and reactions
    destination_urls = extract_destination_urls(message)
    reactions_count, reaction_breakdown = extract_reactions(message)
    views = int(getattr(message, "views", 0) or 0)
    forwards = int(getattr(message, "forwards", 0) or 0)

    # Link articles
    linked_article_ids, linked_sponsors = link_website_articles(destination_urls)

    # Detect sponsorship
    is_sponsored, raw_sponsors, evidence, disc_type = detect_sponsorship(
        text=text,
        publisher=publisher,
        url=post_url,
    )

    # If linked to an active sponsored website article, inherit sponsorship
    if not is_sponsored and linked_article_ids and linked_sponsors:
        is_sponsored = True
        raw_sponsors = list(linked_sponsors)
        evidence = f"Linked active sponsored article: {linked_article_ids[0]}"
        disc_type = "linked_sponsored_article"
    elif is_sponsored and not raw_sponsors and linked_sponsors:
        raw_sponsors = list(linked_sponsors)

    media_urls = []
    if getattr(message, "photo", None):
        media_urls.append(f"telegram_photo_{message.photo.id}")
    elif getattr(message, "video", None):
        media_urls.append(f"telegram_video_{message.video.id}")

    raw_post = {
        "post_id": post_id,
        "channel": channel_username,
        "channel_id": raw_channel_id,
        "message_id": message_id,
        "publisher": publisher,
        "post_url": post_url,
        "published_at": pub_at.isoformat(),
        "text": text,
        "media_urls": media_urls,
        "destination_urls": destination_urls,
        "is_sponsored": is_sponsored,
        "sponsors_raw": raw_sponsors,
        "sponsorship_evidence": evidence,
        "linked_article_ids": linked_article_ids,
        "views": views,
        "forwards": forwards,
        "reactions": reactions_count,
        "reaction_breakdown": reaction_breakdown,
        "discovery_method": discovery_method,
        "discovery_delay_seconds": discovery_delay_seconds,
    }

    if save:
        try:
            merge_raw_telegram_posts([raw_post])
        except Exception as e:
            logger.error(f"Failed to merge raw telegram post {post_id}: {e}")

    # If sponsored, classify and merge into branded_content.sponsors
    if is_sponsored:
        logger.info(f"SPONSORED TELEGRAM POST DETECTED: {post_id} ({publisher}) - Sponsors: {raw_sponsors}")
        s_record_id = deterministic_telegram_record_id(channel_username, message_id)
        title_line = text.split("\n")[0][:120].strip() if text else "Sponsored Telegram Post"

        sponsor_rec = {
            "record_id": s_record_id,
            "source_platform": "telegram",
            "content_type": "telegram_post",
            "publisher": publisher,
            "content_url": post_url,
            "title": title_line,
            "content_text": text,
            "published_at": pub_at.isoformat(),
            "sponsors_raw": raw_sponsors,
            "sponsorship_evidence": evidence,
            "review_status": "PENDING",
        }

        # Classify sponsor
        try:
            classifications = classify_record(sponsor_rec, dictionary=dictionary)
            sponsor_rec["classifications"] = classifications
        except Exception as e:
            logger.warning(f"Classification failed for {s_record_id}: {e}")
            sponsor_rec["classifications"] = []

        if save:
            try:
                merge_sponsors([sponsor_rec])
            except Exception as e:
                logger.error(f"Failed to merge sponsored record {s_record_id}: {e}")

            log_operation_event(
                event_type="TELEGRAM_SPONSOR_DISCOVERED",
                status="SUCCESS",
                actor="telegram_worker",
                target_id=s_record_id,
                affected_record_ids=[s_record_id],
                details={
                    "channel": channel_username,
                    "message_id": message_id,
                    "publisher": publisher,
                    "discovery_method": discovery_method,
                    "discovery_delay_seconds": discovery_delay_seconds,
                    "sponsors_raw": raw_sponsors,
                    "evidence": evidence,
                },
            )

        # Enqueue performance tracking checkpoints
        enqueue_checkpoints_for_post(raw_post)

    return raw_post


def enqueue_checkpoints_for_post(post: Dict[str, Any]) -> None:
    """Enqueues all due or upcoming standard checkpoints (1h, 3h, 8h, 24h, 48h) for a sponsored post."""
    pub_at_val = post.get("published_at")
    if isinstance(pub_at_val, str):
        pub_at = datetime.fromisoformat(pub_at_val.replace("Z", "+00:00"))
    elif isinstance(pub_at_val, datetime):
        pub_at = pub_at_val
    else:
        pub_at = datetime.now(timezone.utc)

    now = datetime.now(timezone.utc)
    for cp in ["1h", "3h", "8h", "24h", "48h"]:
        delta = CHECKPOINTS[cp]
        target_time = pub_at + delta
        win_start, win_end = CHECKPOINT_WINDOWS[cp]
        target_start = pub_at + win_start
        target_expiry = pub_at + win_end

        # Only enqueue if not already past the 45-minute grace window
        if now <= target_expiry:
            key = f"{post.get('post_id')}_{cp}"
            if key not in ACTIVE_CHECKPOINT_KEYS:
                ACTIVE_CHECKPOINT_KEYS.add(key)
                item = {
                    "key": key,
                    "target_time": target_time,
                    "target_start": target_start,
                    "target_expiry": target_expiry,
                    "post_id": post.get("post_id"),
                    "channel": post.get("channel"),
                    "channel_id": post.get("channel_id"),
                    "message_id": int(post.get("message_id") or 0),
                    "publisher": post.get("publisher"),
                    "post_url": post.get("post_url"),
                    "published_at": pub_at,
                    "checkpoint": cp,
                }
                CHECKPOINT_QUEUE.put_nowait((target_time.timestamp(), item))
                logger.info(f"Enqueued checkpoint '{cp}' for {post.get('post_id')} (target: {target_time.isoformat()})")

                # Persist scheduled pending checkpoint to BigQuery
                try:
                    ch = str(post.get("channel") or "").lower().replace("@", "")
                    mid = int(post.get("message_id") or 0)
                    pending_obs = build_metric_observation(
                        record_id=str(post.get("post_id")),
                        native_post_id=f"{ch}:{mid}",
                        publisher=str(post.get("publisher")),
                        post_url=str(post.get("post_url")),
                        published_at=pub_at,
                        checkpoint=cp,
                        views=None,
                        forwards=None,
                        reactions=None,
                        captured_at=target_time,
                        status="pending",
                    )
                    merge_metrics([pending_obs])
                except Exception as e:
                    logger.debug(f"Could not persist pending checkpoint {key}: {e}")


async def checkpoint_worker(client: TelegramClient, entities: Dict[str, Any]) -> None:
    """Continuously monitors and captures due checkpoints without busy polling."""
    logger.info("Starting Telegram checkpoint tracking worker...")
    while RUNNING:
        try:
            timestamp, item = await CHECKPOINT_QUEUE.get()
            target_time: datetime = item["target_time"]
            target_start: datetime = item["target_start"]
            target_expiry: datetime = item["target_expiry"]
            now = datetime.now(timezone.utc)

            # If still before target window, sleep until target start
            if now < target_start:
                sleep_secs = max(1.0, (target_start - now).total_seconds())
                # Re-enqueue and sleep
                CHECKPOINT_QUEUE.put_nowait((timestamp, item))
                await asyncio.sleep(min(sleep_secs, 30.0))
                continue

            # If past the grace window, mark checkpoint missed
            if now > target_expiry:
                logger.warning(f"Checkpoint '{item['checkpoint']}' for {item['post_id']} expired (grace window passed).")
                ACTIVE_CHECKPOINT_KEYS.discard(item["key"])
                continue

            # Window is active: retrieve live metrics via Telethon MTProto
            channel = item["channel"]
            message_id = item["message_id"]
            entity = entities.get(channel.lower()) or entities.get(channel)
            if not entity:
                try:
                    entity = await client.get_entity(channel)
                    entities[channel.lower()] = entity
                except Exception as e:
                    logger.error(f"Could not resolve entity for {channel}: {e}")

            if entity:
                try:
                    msg = await client.get_messages(entity, ids=message_id)
                    if msg:
                        views = int(getattr(msg, "views", 0) or 0)
                        forwards = int(getattr(msg, "forwards", 0) or 0)
                        reactions_count, reaction_breakdown = extract_reactions(msg)
                        captured_at = datetime.now(timezone.utc)

                        obs = build_metric_observation(
                            record_id=item["post_id"],
                            native_post_id=f"{channel}:{message_id}",
                            publisher=item["publisher"],
                            post_url=item["post_url"],
                            published_at=item["published_at"],
                            checkpoint=item["checkpoint"],
                            views=views,
                            forwards=forwards,
                            reactions=reactions_count,
                            reaction_breakdown=reaction_breakdown,
                            captured_at=captured_at,
                            status="captured",
                        )

                        merge_metrics([obs])
                        logger.info(
                            f"CAPTURED CHECKPOINT '{item['checkpoint']}' for {item['post_id']}: "
                            f"views={views}, forwards={forwards}, reactions={reactions_count} "
                            f"(age={(captured_at - item['published_at']).total_seconds():.0f}s)"
                        )

                        log_operation_event(
                            event_type="TELEGRAM_CHECKPOINT_CAPTURED",
                            status="SUCCESS",
                            actor="telegram_worker",
                            target_id=obs["record_id"],
                            affected_record_ids=[item["post_id"]],
                            details={
                                "checkpoint": item["checkpoint"],
                                "views": views,
                                "forwards": forwards,
                                "reactions": reactions_count,
                                "post_age_seconds": obs["post_age_seconds"],
                            },
                        )
                except FloodWaitError as e:
                    logger.warning(f"Telegram FloodWaitError capturing metrics: waiting {e.seconds}s")
                    await asyncio.sleep(e.seconds)
                    CHECKPOINT_QUEUE.put_nowait((timestamp, item))
                    continue
                except Exception as e:
                    logger.error(f"Failed to retrieve message metrics for {item['post_id']}: {e}")

            ACTIVE_CHECKPOINT_KEYS.discard(item["key"])
            CHECKPOINT_QUEUE.task_done()

        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Unexpected error in checkpoint_worker: {e}")
            await asyncio.sleep(5.0)


async def startup_catchup_and_reconcile(client: TelegramClient, dictionary: Any) -> None:
    """Queries active sponsored posts from BigQuery and enqueues any due or future checkpoints."""
    logger.info("Running startup catch-up & checkpoint reconciliation...")
    try:
        from google.cloud import bigquery
        bq = get_bigquery_client(location="asia-southeast1")

        # Retrieve sponsored Telegram posts from last 48 hours
        query = f"""
        SELECT post_id, channel, message_id, publisher, post_url, published_at
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
        WHERE is_sponsored = TRUE
          AND published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 48 HOUR)
        """
        posts = [dict(r) for r in bq.query(query).result()]

        # Retrieve existing captured checkpoints
        cap_query = f"""
        SELECT DISTINCT post_id, checkpoint
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_METRICS_TABLE}`
        WHERE status = 'captured'
          AND captured_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 49 HOUR)
        """
        captured_pairs = {(r.post_id, r.checkpoint) for r in bq.query(cap_query).result()}

        enqueued_count = 0
        now = datetime.now(timezone.utc)
        for post in posts:
            pub_at: datetime = post["published_at"]
            if pub_at.tzinfo is None:
                pub_at = pub_at.replace(tzinfo=timezone.utc)

            for cp in ["1h", "3h", "8h", "24h", "48h"]:
                pair = (post["post_id"], cp)
                if pair in captured_pairs:
                    continue

                delta = CHECKPOINTS[cp]
                target_time = pub_at + delta
                win_start, win_end = CHECKPOINT_WINDOWS[cp]
                target_expiry = pub_at + win_end

                if now <= target_expiry:
                    enqueue_checkpoints_for_post(post)
                    enqueued_count += 1

        logger.info(f"Startup catch-up complete: {enqueued_count} upcoming/due checkpoints enqueued.")
    except Exception as e:
        logger.warning(f"Startup catch-up reconciliation failed: {e}")


async def ensure_channel_memberships(client: TelegramClient, entities: Dict[str, Any]) -> bool:
    """Verifies that the authenticated Telethon user account is an active member/participant
    of all 9 official Singapore news publisher channels to ensure real-time MTProto push events."""
    logger.info("Verifying MTProto channel memberships for real-time push event delivery...")
    all_ok = True
    for uname, entity in entities.items():
        try:
            is_joined = False
            try:
                await client(GetParticipantRequest(channel=entity, participant="me"))
                is_joined = True
            except Exception:
                is_joined = False

            if not is_joined:
                logger.info(f"Account not joined to @{uname}. Joining channel...")
                try:
                    await client(JoinChannelRequest(channel=entity))
                    logger.info(f"Successfully joined @{uname}!")
                except UserAlreadyParticipantError:
                    pass
                except Exception as je:
                    logger.error(f"Failed to join @{uname}: {je}")
                    all_ok = False
            else:
                logger.info(f"  [JOINED] @{uname} membership verified.")
        except Exception as e:
            logger.warning(f"Error checking membership for @{uname}: {e}")
            all_ok = False
    return all_ok


async def periodic_gap_recovery(
    client: TelegramClient,
    entities: Dict[str, Any],
    dictionary: Any,
    interval_seconds: int = 1800,
) -> None:
    """Periodically queries latest message IDs to detect and recover any gap from brief network drops."""
    logger.info("Starting periodic MTProto gap recovery task (interval: 30m)...")
    while RUNNING:
        try:
            await asyncio.sleep(interval_seconds)
            logger.info("Executing periodic gap check across all 9 channels...")
            from google.cloud import bigquery
            bq = get_bigquery_client(location="asia-southeast1")

            q = f"""
            SELECT LOWER(channel) as ch, MAX(message_id) as max_mid
            FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
            WHERE published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 24 HOUR)
            GROUP BY ch
            """
            max_mids = {r.ch: r.max_mid for r in bq.query(q).result()}

            for uname, entity in entities.items():
                last_id = max_mids.get(uname.lower())
                if not last_id:
                    continue
                async for msg in client.iter_messages(entity, min_id=last_id, limit=50):
                    if msg and msg.id:
                        logger.info(f"Gap recovery found missing msg {msg.id} on @{uname}")
                        await process_telegram_message(
                            message=msg,
                            client=client,
                            dictionary=dictionary,
                            channel_entity=entity,
                            save=True,
                            discovery_method="gap_catchup",
                        )
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"Error in periodic_gap_recovery: {e}")


async def backfill_historical_messages(
    client: TelegramClient,
    dictionary: Any,
    entities: Dict[str, Any],
    days: int = 30,
) -> int:
    """Backfills historical messages across all 9 channels up to the specified days using batch merging."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    logger.info(f"Starting historical backfill across 9 channels from {cutoff.isoformat()} ({days} days)...")
    # Warm up article URL cache before iterating
    get_article_url_map()
    total_ingested = 0

    for uname, entity in entities.items():
        logger.info(f"Backfilling channel @{uname}...")
        channel_count = 0
        raw_posts_batch: List[Dict[str, Any]] = []
        sponsors_batch: List[Dict[str, Any]] = []

        try:
            async for msg in client.iter_messages(entity, offset_date=cutoff, reverse=True, limit=500):
                if not msg or not msg.id:
                    continue
                # Process message without immediate single-row save
                res = await process_telegram_message(
                    message=msg,
                    client=client,
                    dictionary=dictionary,
                    channel_entity=entity,
                    save=False,
                )
                if not res:
                    continue

                raw_posts_batch.append(res)
                if res.get("is_sponsored"):
                    s_record_id = deterministic_telegram_record_id(res["channel"], res["message_id"])
                    title_line = res["text"].split("\n")[0][:120].strip() if res["text"] else "Sponsored Telegram Post"
                    sponsor_rec = {
                        "record_id": s_record_id,
                        "source_platform": "telegram",
                        "content_type": "telegram_post",
                        "publisher": res["publisher"],
                        "content_url": res["post_url"],
                        "title": title_line,
                        "content_text": res["text"],
                        "published_at": res["published_at"],
                        "sponsors_raw": res["sponsors_raw"],
                        "sponsorship_evidence": res["sponsorship_evidence"],
                        "review_status": "PENDING",
                    }
                    try:
                        sponsor_rec["classifications"] = classify_record(sponsor_rec, dictionary=dictionary)
                    except Exception as e:
                        logger.warning(f"Classification failed for {s_record_id}: {e}")
                        sponsor_rec["classifications"] = []
                    sponsors_batch.append(sponsor_rec)

                channel_count += 1
                total_ingested += 1

                # Flush batches in chunks of 50
                if len(raw_posts_batch) >= 50:
                    try:
                        merge_raw_telegram_posts(raw_posts_batch)
                    except Exception as e:
                        logger.error(f"Error merging raw posts batch: {e}")
                    raw_posts_batch.clear()

                    if sponsors_batch:
                        try:
                            merge_sponsors(sponsors_batch)
                        except Exception as e:
                            logger.error(f"Error merging sponsors batch: {e}")
                        sponsors_batch.clear()

                    logger.info(f"@{uname}: Ingested {channel_count} messages so far...")
                    await asyncio.sleep(0.2)

            # Flush any remaining messages for this channel
            if raw_posts_batch:
                try:
                    merge_raw_telegram_posts(raw_posts_batch)
                except Exception as e:
                    logger.error(f"Error merging final raw posts batch for @{uname}: {e}")
            if sponsors_batch:
                try:
                    merge_sponsors(sponsors_batch)
                except Exception as e:
                    logger.error(f"Error merging final sponsors batch for @{uname}: {e}")

        except FloodWaitError as e:
            logger.warning(f"FloodWait on @{uname}: sleeping {e.seconds}s")
            await asyncio.sleep(e.seconds)
        except Exception as e:
            logger.error(f"Error backfilling @{uname}: {e}")

        logger.info(f"Completed @{uname}: {channel_count} messages ingested.")

    log_operation_event(
        event_type="TELEGRAM_HISTORICAL_BACKFILL",
        status="SUCCESS",
        actor="telegram_worker",
        details={"days": days, "total_messages_ingested": total_ingested},
    )
    logger.info(f"Historical backfill finished. Total messages ingested: {total_ingested}.")
    return total_ingested


async def main() -> None:
    """Main persistent worker entry point."""
    global RUNNING

    parser = argparse.ArgumentParser(description="BIM Persistent Telegram Ingestion and Tracking Worker")
    parser.add_argument("--backfill", type=int, nargs="?", const=30, default=None, help="Run historical backfill for N days")
    parser.add_argument("--single-run", action="store_true", help="Run once and exit")
    parsed_args, _ = parser.parse_known_args()

    # Enforce single-instance execution via exclusive OS file lock
    lock_handle = acquire_instance_lock()

    api_id, api_hash, session_str = resolve_credentials()

    if not api_id or not api_hash or not session_str:
        logger.error("Missing required Telegram MTProto credentials. Worker cannot start.")
        sys.exit(1)

    logger.info(f"Initializing Telethon MTProto client with API ID: {api_id}...")
    client = TelegramClient(StringSession(session_str), api_id, api_hash)
    await client.connect()

    if not await client.is_user_authorized():
        logger.error("Telethon session is not authorized. Please re-authenticate.")
        sys.exit(1)

    me = await client.get_me()
    logger.info(f"Authenticated as Telegram User: {getattr(me, 'first_name', '')} (ID: {me.id})")

    # Load canonical sponsor dictionary
    logger.info("Loading authoritative sponsor dictionary from BigQuery...")
    dictionary = load_dictionary()
    logger.info(f"Dictionary loaded with {len(dictionary.exact_index)} exact entries.")

    # Resolve all 9 channel entities
    entities: Dict[str, Any] = {}
    channel_peer_ids: List[int] = []

    for uname, raw_id in TELEGRAM_CHANNEL_IDS.items():
        try:
            ent = await client.get_entity(uname)
            entities[uname.lower()] = ent
            channel_peer_ids.append(ent.id)
            logger.info(f"Resolved @{uname} -> Entity ID: {ent.id} (Title: {getattr(ent, 'title', uname)})")
        except Exception as e:
            logger.warning(f"Could not resolve entity @{uname} directly by username, trying ID {raw_id}: {e}")
            try:
                ent = await client.get_entity(PeerChannel(raw_id))
                entities[uname.lower()] = ent
                channel_peer_ids.append(ent.id)
                logger.info(f"Resolved channel ID {raw_id} -> Title: {getattr(ent, 'title', uname)}")
            except Exception as e2:
                logger.error(f"Failed to resolve channel {uname} ({raw_id}): {e2}")

    # Ensure account is joined to all 9 channels for real-time push events
    await ensure_channel_memberships(client, entities)

    # Register real-time event handlers
    @client.on(events.NewMessage(chats=channel_peer_ids))
    async def handle_new_message(event: events.NewMessage.Event) -> None:
        try:
            logger.info(f"Real-time message received on chat {event.chat_id} (msg_id: {event.message.id})")
            await process_telegram_message(
                message=event.message,
                client=client,
                dictionary=dictionary,
                save=True,
                discovery_method="mtproto_realtime",
            )
        except Exception as e:
            logger.error(f"Error handling new Telegram message: {e}")

    @client.on(events.MessageEdited(chats=channel_peer_ids))
    async def handle_edited_message(event: events.MessageEdited.Event) -> None:
        try:
            logger.info(f"Message edited on chat {event.chat_id} (msg_id: {event.message.id})")
            await process_telegram_message(
                message=event.message,
                client=client,
                dictionary=dictionary,
                save=True,
                discovery_method="mtproto_edited",
            )
        except Exception as e:
            logger.error(f"Error handling edited Telegram message: {e}")

    # Start non-polling checkpoint tracker
    checkpoint_task = asyncio.create_task(checkpoint_worker(client, entities))

    # Start periodic gap recovery task
    gap_task = asyncio.create_task(periodic_gap_recovery(client, entities, dictionary))

    # Catch up on any pending checkpoints from the last 48 hours
    await startup_catchup_and_reconcile(client, dictionary)

    # Log operational startup event
    log_operation_event(
        event_type="TELEGRAM_WORKER_STARTED",
        status="SUCCESS",
        actor="telegram_worker",
        details={
            "channels_monitored": list(TELEGRAM_CHANNEL_IDS.keys()),
            "channel_count": len(entities),
        },
    )

    # Check if backfill flag was passed
    if parsed_args.backfill is not None:
        days = parsed_args.backfill
        await backfill_historical_messages(client, dictionary, entities, days=days)

    logger.info("BIM Telegram Worker is live and actively listening to all 9 channels 24/7.")

    # Graceful termination handlers
    def stop_worker(*args: Any) -> None:
        nonlocal checkpoint_task, gap_task
        logger.info("Termination signal received. Shutting down gracefully...")
        checkpoint_task.cancel()
        gap_task.cancel()
        res = client.disconnect()
        if asyncio.iscoroutine(res):
            asyncio.create_task(res)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_worker)
        except NotImplementedError:
            pass

    await client.run_until_disconnected()
    logger.info("BIM Telegram Worker stopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
