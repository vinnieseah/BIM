"""
BIM Telegram MTProto Ingestion Pipeline using Telethon.

Replaces legacy Apify Telegram pipeline with direct Telegram MTProto API client.
Features:
- Hourly incremental collection with cursor tracking (last processed message_id per channel)
- Rate limiting and FloodWaitError backoff handling
- Native channel and message ID preservation
- Integrated sponsorship detection via unified sponsor_detection engine
- Standardized sponsored content record output for BigQuery ingestion
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pipeline import config
from pipeline.database import (
    fetch_telegram_channel_cursors,
    get_bigquery_client,
    merge_raw_telegram_posts,
    merge_sponsors,
)
from pipeline.ingestion.sponsor_detection import detect_sponsorship, enrich_from_known_articles
from pipeline.normalize import (
    deterministic_telegram_record_id,
    normalize_publisher,
)

logger = logging.getLogger("bim.ingestion.telegram")

# Configured Singapore News Publisher Channels (Case-Insensitive Mapping)
CONFIGURED_CHANNELS: Dict[str, str] = {
    k.lower(): v for k, v in config.CONFIGURED_TELEGRAM_CHANNELS.items()
}


def format_telegram_record(
    publisher: str,
    channel: str,
    message_id: int,
    published_at: datetime,
    text: str,
    raw_sponsors: List[str],
    sponsorship_evidence: str,
    disclosure_type: Optional[str] = None,
    views: int = 0,
    forwards: int = 0,
    reactions_count: int = 0,
    media_urls: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Builds standardized sponsored placement record for BigQuery."""
    post_url = f"https://t.me/{channel}/{message_id}"
    record_id = deterministic_telegram_record_id(channel, message_id)
    native_post_id = f"{channel}:{message_id}"

    return {
        "record_id": record_id,
        "source_platform": "telegram",
        "content_type": "telegram_post",
        "publisher": publisher,
        "content_url": post_url,
        "title": text.split("\n")[0][:120].strip() if text else "Untitled",
        "content_text": text or "",
        "published_at": published_at.astimezone(timezone.utc).isoformat(),
        "sponsors_raw": raw_sponsors,
        "media_urls": media_urls or [],
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "native_post_id": native_post_id,
        "sponsorship_evidence": sponsorship_evidence,
        "disclosure_type": disclosure_type or "explicit_commercial",
        "sponsorship_status": "confirmed",
        "metrics": {
            "views": views,
            "forwards": forwards,
            "reactions": reactions_count,
        },
    }


class TelegramAuthorizationError(RuntimeError):
    """Raised when Telegram MTProto client is not authenticated or session is invalid."""
    pass


class TelegramIngestionClient:
    """Telethon MTProto client wrapper with incremental collection and FloodWait handling."""

    def __init__(
        self,
        api_id: int = config.TELEGRAM_API_ID,
        api_hash: str = config.TELEGRAM_API_HASH,
        session_name: str = "bim_telegram_session",
    ):
        self.api_id = api_id
        self.api_hash = api_hash
        self.session_name = session_name
        self._client = None

    async def get_client(self):
        """Initializes Telethon TelegramClient using StringSession or file session."""
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        session_str = os.environ.get("TELEGRAM_SESSION_STRING", "").strip()
        session = StringSession(session_str) if session_str else self.session_name

        self._client = TelegramClient(session, self.api_id, self.api_hash)
        await self._client.connect()
        return self._client

    async def fetch_channel_messages(
        self,
        channel_username: str,
        min_id: int = 0,
        limit: int = 100,
    ) -> List[Any]:
        """
        Fetches messages from a public Telegram channel using authenticated MTProto API.
        Strictly requires an authorized Telethon session; does not silently fall back to web scraping.
        """
        from telethon.errors import FloodWaitError

        client = await self.get_client()
        if not await client.is_user_authorized():
            raise TelegramAuthorizationError(
                f"Telethon session '{self.session_name}' is not authorized. "
                "Authenticated MTProto is required. Please run 'python scripts/authenticate_telegram.py' to authenticate."
            )

        messages = []
        try:
            entity = await client.get_entity(channel_username)
            async for message in client.iter_messages(entity, min_id=min_id, limit=limit):
                messages.append(message)
        except FloodWaitError as e:
            logger.warning(f"Telegram FloodWaitError on {channel_username}: waiting {e.seconds}s")
            await asyncio.sleep(e.seconds)
            return await self.fetch_channel_messages(channel_username, min_id, limit)
        except Exception as e:
            logger.error(f"Telethon MTProto fetch failed for {channel_username}: {e}")
            raise

        return messages

    async def disconnect(self):
        if self._client:
            try:
                await self._client.disconnect()
            except Exception:
                pass


def process_raw_posts(
    posts: List[Dict[str, Any]],
    known_website_articles: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Processes a list of raw Telegram message dictionaries (from Telethon or BigQuery fixture)
    and extracts all verified sponsored posts.
    """
    sponsored_records: List[Dict[str, Any]] = []

    for p in posts:
        text = p.get("text") or ""
        channel = p.get("channel") or ""
        msg_id = int(p.get("message_id") or 0)

        chan_clean = channel.lower().replace("@", "").strip()
        pub_cand = CONFIGURED_CHANNELS.get(chan_clean, channel)
        publisher = normalize_publisher(pub_cand)
        if not publisher:
            logger.warning(f"Quarantining Telegram post with unmapped publisher: '{channel}' (msg {msg_id})")
            continue

        pub_at = p.get("published_at")
        if isinstance(pub_at, str):
            dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00"))
        elif isinstance(pub_at, datetime):
            dt = pub_at
        else:
            dt = datetime.now(timezone.utc)

        is_sponsored, raw_sponsors, evidence, disc_type = detect_sponsorship(
            text=text,
            publisher=publisher,
            url=p.get("post_url"),
        )

        # All verified sponsored content enters branded_content.sponsors, even if sponsor is unknown
        if is_sponsored:
            record = format_telegram_record(
                publisher=publisher,
                channel=channel,
                message_id=msg_id,
                published_at=dt,
                text=text,
                raw_sponsors=raw_sponsors,
                sponsorship_evidence=evidence or "Commercial disclosure detected",
                disclosure_type=disc_type,
                views=int(p.get("views") or 0),
                forwards=int(p.get("forwards") or 0),
                reactions_count=int(p.get("reactions_count") or p.get("reactions") or 0),
                media_urls=p.get("media_urls") or [],
            )
            sponsored_records.append(record)

    if known_website_articles:
        enrich_from_known_articles(sponsored_records, known_website_articles)

    return sponsored_records


def ingest_telegram(
    save: bool = True,
    since_msg_ids: Optional[Dict[str, int]] = None,
    known_website_articles: Optional[List[Dict[str, Any]]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    channel: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Unified Telegram ingestion workflow:
    1. Collects messages via Telethon MTProto client (or queries raw_ingestion cache).
    2. Runs unified sponsorship detection and extracts sponsors.
    3. Atomically merges confirmed records into BigQuery branded_content.sponsors.
    """
    raw_posts = []
    cursors = since_msg_ids if since_msg_ids is not None else fetch_telegram_channel_cursors(overlap=15)

    # Attempt live Telethon fetch if credentials configured
    if config.TELEGRAM_API_ID and config.TELEGRAM_API_HASH:
        client = TelegramIngestionClient(
            api_id=config.TELEGRAM_API_ID,
            api_hash=config.TELEGRAM_API_HASH,
            session_name="bim_telegram_session",
        )

        async def _fetch_all():
            all_raw = []
            target_channels = [channel] if channel else list(config.CONFIGURED_TELEGRAM_CHANNELS.keys())
            for ch in target_channels:
                ch_clean = ch.lower().replace("@", "").strip()
                min_id = cursors.get(ch_clean, 0)
                messages = await client.fetch_channel_messages(ch, min_id=min_id, limit=100)
                for m in messages:
                    t = getattr(m, "message", "") or ""
                    if not t:
                        continue
                    v = getattr(m, "views", 0) or 0
                    f = getattr(m, "forwards", 0) or 0
                    r_cnt = 0
                    rx_breakdown = {}
                    if getattr(m, "reactions", None) and getattr(m.reactions, "results", None):
                        for res in m.reactions.results:
                            em = getattr(res.reaction, "emoticon", None) or "other"
                            rx_breakdown[em] = getattr(res, "count", 0)
                        r_cnt = sum(rx_breakdown.values())

                    pub_cand = CONFIGURED_CHANNELS.get(ch_clean, ch_clean)
                    publisher = normalize_publisher(pub_cand) or pub_cand
                    post_url = f"https://t.me/{ch_clean}/{m.id}"
                    is_sp, raw_sponsors, evidence, disc_type = detect_sponsorship(
                        text=t,
                        publisher=publisher,
                        url=post_url,
                    )

                    # Extract destination URLs from text, embedded hyperlinks, and inline buttons
                    dest_urls = list(dict.fromkeys(re.findall(r'https?://[^\s<>"\'\)]+', t)))
                    if getattr(m, "entities", None):
                        for ent in m.entities:
                            u = getattr(ent, "url", None)
                            if u and u not in dest_urls:
                                dest_urls.append(u)
                    if getattr(m, "reply_markup", None) and getattr(m.reply_markup, "rows", None):
                        for row in m.reply_markup.rows:
                            for btn in getattr(row, "buttons", []):
                                bu = getattr(btn, "url", None)
                                if bu and bu not in dest_urls:
                                    dest_urls.append(bu)

                    all_raw.append({
                        "channel": ch_clean,
                        "channel_id": getattr(m.peer_id, "channel_id", ch_clean) if hasattr(m, "peer_id") else ch_clean,
                        "message_id": m.id,
                        "publisher": publisher,
                        "post_url": post_url,
                        "text": t,
                        "published_at": m.date.isoformat() if getattr(m, "date", None) else None,
                        "destination_urls": dest_urls,
                        "is_sponsored": is_sp,
                        "sponsors_raw": raw_sponsors,
                        "sponsorship_evidence": evidence or ("Commercial disclosure detected" if is_sp else None),
                        "views": v,
                        "forwards": f,
                        "reactions": r_cnt,
                        "raw_data": json.dumps({"reactions_breakdown": rx_breakdown}) if rx_breakdown else None,
                    })
            await client.disconnect()
            return all_raw

        try:
            raw_posts = asyncio.run(_fetch_all())
            if raw_posts and save:
                try:
                    merge_raw_telegram_posts(raw_posts)
                except Exception as me:
                    logger.warning(f"Failed to merge raw telegram posts into BigQuery: {me}")
        except Exception as e:
            logger.warning(f"Live Telethon fetch skipped or failed: {e}.")

    if not raw_posts:
        logger.info("Fetching raw Telegram posts from BigQuery raw_ingestion cache...")
        bq = get_bigquery_client()
        date_filter = "loaded_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)"
        if start_date and end_date:
            date_filter = f"published_at >= '{start_date} 00:00:00+08' AND published_at < '{end_date} 00:00:00+08'"
        chan_filter = f"AND LOWER(channel) = '{channel.lower()}'" if channel else ""

        query = f"""
        SELECT p.channel, p.message_id, p.text, p.published_at,
               COALESCE(m.views, 0) AS views,
               COALESCE(m.forwards, 0) AS forwards,
               COALESCE(m.reactions, 0) AS reactions,
               p.post_url
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}` p
        LEFT JOIN `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_METRICS_TABLE}` m
          ON p.post_id = m.post_id AND m.checkpoint = 'baseline'
        WHERE {date_filter.replace('loaded_at', 'p.loaded_at').replace('published_at', 'p.published_at')} {chan_filter.replace('channel', 'p.channel')}
        ORDER BY p.published_at
        """
        raw_posts = [dict(r) for r in bq.query(query).result()]

    sponsored_records = process_raw_posts(raw_posts, known_website_articles=known_website_articles)
    logger.info(f"Detected {len(sponsored_records)} sponsored Telegram posts.")

    if save and sponsored_records:
        merge_sponsors(sponsored_records)

    return sponsored_records
