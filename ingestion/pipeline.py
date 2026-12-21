"""
BIM V3.0 Ingestion & Orchestration Pipeline.
Provides straightforward orchestration functions:
- ingest_website(start, end)
- ingest_telegram()
- classify_pending()
- track_metrics()
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import config
from classifier.classifier import classify_records, load_dictionary
from database.client import (
    fetch_dictionary,
    fetch_due_metrics_posts,
    fetch_pending_classifications,
    get_bigquery_client,
    merge_industry_output,
    merge_metrics,
    merge_sponsors,
)
from ingestion.telegram import TelegramIngestionClient, process_raw_posts
from ingestion.website.scraper import normalize_articles, scrape_publishers
from tracking.metrics_tracker import track_metrics_for_posts

logger = logging.getLogger("bim.pipeline")


def ingest_website(
    start_date: str,
    end_date: str,
    publishers: Optional[List[str]] = None,
    save: bool = True,
) -> List[Dict[str, Any]]:
    """
    Scrapes the 9 website publishers over the specified date window,
    normalizes records, and merges them into BigQuery.
    """
    logger.info(f"Starting website ingestion for window: {start_date} to {end_date}")
    articles = scrape_publishers(start_date, end_date, publishers=publishers)
    normalized_records = normalize_articles(articles)
    logger.info(f"Scraped and normalized {len(normalized_records)} website placements.")

    if save and normalized_records:
        merge_sponsors(normalized_records)

    return normalized_records


def ingest_telegram(
    since_msg_ids: Optional[Dict[str, int]] = None,
    save: bool = True,
    known_website_articles: Optional[List[Dict[str, Any]]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Fetches incremental messages from configured public Telegram channels via MTProto,
    extracts commercial disclosures and CTA shortlinks, and merges records into BigQuery.
    """
    import asyncio

    logger.info("Starting Telegram MTProto ingestion...")
    client = TelegramIngestionClient(
        api_id=config.TELEGRAM_API_ID,
        api_hash=config.TELEGRAM_API_HASH,
        session_name="bim_telegram_session",
    )

    async def _fetch_all():
        all_raw_posts = []
        for channel in config.CONFIGURED_TELEGRAM_CHANNELS:
            min_id = (since_msg_ids or {}).get(channel, 0)
            messages = await client.fetch_channel_messages(channel, min_id=min_id, limit=100)
            for m in messages:
                text = getattr(m, "message", "") or ""
                if not text:
                    continue
                # Extract views, forwards, reactions
                views = getattr(m, "views", 0) or 0
                forwards = getattr(m, "forwards", 0) or 0
                reactions = 0
                if getattr(m, "reactions", None) and getattr(m.reactions, "results", None):
                    reactions = sum(getattr(r, "count", 0) for r in m.reactions.results)

                all_raw_posts.append({
                    "channel": channel,
                    "message_id": m.id,
                    "text": text,
                    "published_at": m.date.isoformat() if getattr(m, "date", None) else None,
                    "views": views,
                    "forwards": forwards,
                    "reactions": reactions,
                })
        await client.disconnect()
        return all_raw_posts

    raw_posts = []
    try:
        raw_posts = asyncio.run(_fetch_all())
    except Exception as e:
        logger.warning(f"Live Telethon fetch skipped or failed: {e}.")

    if not raw_posts:
        logger.info("Live Telethon returned 0 posts (or session inactive). Fetching from BigQuery raw cache...")
        bq = get_bigquery_client()
        date_filter = "loaded_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)"
        if start_date and end_date:
            date_filter = f"published_at >= '{start_date} 00:00:00+08' AND published_at < '{end_date} 00:00:00+08'"
        query = f"""
        SELECT channel, message_id, text, published_at, views, forwards, reactions_count AS reactions, post_url
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
        WHERE {date_filter}
        ORDER BY published_at
        """
        raw_posts = [dict(r) for r in bq.query(query).result()]

    sponsored_records = process_raw_posts(raw_posts, known_website_articles=known_website_articles)
    logger.info(f"Detected {len(sponsored_records)} sponsored Telegram posts.")

    if save and sponsored_records:
        merge_sponsors(sponsored_records)

    return sponsored_records


def classify_pending(
    save: bool = True,
    limit: int = 100,
    records: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieves pending unclassified records (or uses provided records),
    runs the dictionary and AI classifier, and merges outputs.
    """
    bq = get_bigquery_client()
    if records:
        pending = records
    else:
        pending = fetch_pending_classifications(bq, limit=limit)

    if not pending:
        logger.info("No pending records to classify.")
        return []

    logger.info(f"Classifying {len(pending)} records...")
    dictionary = load_dictionary(bq)
    url_hints = {}
    for rec in pending:
        u = rec.get("content_url")
        sps = rec.get("sponsors_raw")
        if u and sps:
            url_hints[u] = sps

    df_outputs = classify_records(pending, dictionary, url_sponsor_hints=url_hints, ai_fallback=True)
    outputs = df_outputs.to_dict("records")

    if save and outputs:
        merge_industry_output(outputs, bq)

    logger.info(f"Classified and saved {len(outputs)} industry_output items.")
    return outputs


def track_metrics(
    as_of: Optional[datetime] = None,
    save: bool = True,
    posts: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieves active sponsored Telegram posts due for tracking (or uses provided posts),
    computes observation checkpoints (1h, 3h, 8h, 24h, 48h), and saves metrics.
    """
    bq = get_bigquery_client()
    if posts:
        due_posts = posts
    else:
        due_posts = fetch_due_metrics_posts(bq, as_of=as_of)

    if not due_posts:
        logger.info("No sponsored posts due for metrics tracking.")
        return []

    logger.info(f"Tracking metrics for {len(due_posts)} sponsored posts...")
    now_dt = as_of or datetime.now(timezone.utc)
    all_observations = track_metrics_for_posts(due_posts, as_of=now_dt)

    if save and all_observations:
        merge_metrics(all_observations, bq)

    logger.info(f"Saved {len(all_observations)} metrics observations.")
    return all_observations
