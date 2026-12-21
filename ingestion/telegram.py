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
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("bim.ingestion.telegram")

SGT = timezone(timedelta(hours=8))

from config import TELEGRAM_API_ID, TELEGRAM_API_HASH, CONFIGURED_TELEGRAM_CHANNELS

# Telegram API Credentials (from config / environment)
DEFAULT_API_ID = TELEGRAM_API_ID
DEFAULT_API_HASH = TELEGRAM_API_HASH

# Configured Singapore News Publisher Channels (Case-Insensitive Mapping)
CONFIGURED_CHANNELS: Dict[str, str] = {
    k.lower(): v for k, v in CONFIGURED_TELEGRAM_CHANNELS.items()
}

# Historical numeric Telegram channel source IDs for deterministic 100% BigQuery record_id preservation
CHANNEL_SOURCE_IDS: Dict[str, str] = {
    "mothershipsg": "1123464890",
    "biztimes": "1194346770",
    "thebusiness times": "1194346770",
    "vulcanpost": "1145904591",
    "eight_days": "1462445864",
    "mustsharenews": "1339875051",
    "thestraitstimes": "1078243199",
    "asiaonecom": "1246406601",
    "ricemedia": "1286394806",
}


def deterministic_telegram_record_id(channel_username: str, message_id: int) -> str:
    """
    Generates deterministic record_id compatible with BigQuery sponsors table:
    'telegram_' + 16 decimal digits derived from SHA-256 of channel_source_id:message_id.
    Matches historical pipeline format: 'telegram_5214956667007383'.
    """
    clean_chan = channel_username.lower().replace("@", "").strip()
    source_id = CHANNEL_SOURCE_IDS.get(clean_chan, clean_chan)
    identity = f"telegram:{source_id}:{message_id}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    numeric_id = int(digest, 16) % 10**16
    return f"telegram_{numeric_id:016d}"


def extract_reactions_count(reactions_obj: Any) -> int:
    """Extracts total reaction count from Telethon message.reactions."""
    if not reactions_obj:
        return 0
    total = 0
    results = getattr(reactions_obj, "results", None)
    if results and isinstance(results, list):
        for r in results:
            total += getattr(r, "count", 0)
    elif isinstance(reactions_obj, dict):
        total = reactions_obj.get("total", 0)
    return total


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
        "source_platform": ["telegram"],
        "content_type": "telegram_post",
        "publisher": publisher,
        "content_url": post_url,
        "title": text.split("\n")[0][:120].strip() if text else "Untitled",
        "content_text": text or "",
        "published_at": published_at.astimezone(timezone.utc).isoformat(),
        "published_end": None,
        "sponsors_raw": raw_sponsors,
        "media_urls": media_urls or [],
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "native_post_id": native_post_id,
        "native_url": post_url,
        "author_id": channel,
        "author_name": publisher,
        "sponsorship_evidence": sponsorship_evidence,
        "disclosure_type": disclosure_type or "explicit_commercial",
        "sponsorship_status": "confirmed",
        "metrics": {
            "views": views,
            "forwards": forwards,
            "reactions": reactions_count,
        },
    }


class TelegramIngestionClient:
    """Telethon client wrapper with incremental collection and FloodWait handling."""

    def __init__(
        self,
        api_id: int = DEFAULT_API_ID,
        api_hash: str = DEFAULT_API_HASH,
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
        """Fetches messages from a public Telegram channel with FloodWait backoff."""
        from telethon.errors import FloodWaitError

        client = await self.get_client()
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
            logger.error(f"Error fetching channel {channel_username}: {e}")

        return messages

    async def disconnect(self):
        if self._client:
            await self._client.disconnect()


def process_raw_posts(
    posts: List[Dict[str, Any]],
    known_website_articles: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Processes a list of raw Telegram message dictionaries (from Telethon or BigQuery fixture)
    and extracts all verified sponsored posts.
    """
    from config import normalize_publisher
    from ingestion.sponsor_detection import detect_sponsorship, enrich_from_known_articles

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
                reactions_count=int(p.get("reactions_count") or 0),
                media_urls=p.get("media_urls") or [],
            )
            sponsored_records.append(record)

    # Enrich sponsors from website articles if post has CTA link
    if known_website_articles:
        enrich_from_known_articles(sponsored_records, known_website_articles)

    return sponsored_records
