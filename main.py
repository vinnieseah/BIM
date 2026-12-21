"""
BIM V3.0 Unified CLI Orchestrator.

Entry point for self-hosted website scraping, Telegram MTProto ingestion,
sponsor classification, and performance metrics tracking.

Usage:
    python main.py --mode=all
    python main.py --mode=website --start-date=2026-12-14 --end-date=2026-12-21
    python main.py --mode=telegram
    python main.py --mode=classify --limit=50
    python main.py --mode=track-metrics
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import config
from ingestion.pipeline import (
    classify_pending,
    ingest_telegram,
    ingest_website,
    track_metrics,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bim.main")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BIM V3.0 Sponsored Content Intelligence Orchestrator"
    )
    parser.add_argument(
        "--mode",
        choices=["all", "website", "telegram", "classify", "track-metrics"],
        default="all",
        help="Pipeline mode to execute (default: all)",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="Start date for website scraping (YYYY-MM-DD or ISO format). Defaults to 7 days ago.",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="End date for website scraping (YYYY-MM-DD or ISO format). Defaults to today.",
    )
    parser.add_argument(
        "--publishers",
        type=str,
        default=None,
        help="Comma-separated publisher filter (e.g. 'AsiaOne,Mothership'). Defaults to all 9.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Run extraction/classification transformations without writing to BigQuery.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum records to fetch for pending classification (default: 100).",
    )
    parser.add_argument(
        "--as-of",
        type=str,
        default=None,
        help="Evaluation timestamp override for metrics tracker (ISO format). Defaults to now.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        default=False,
        help="Enable DEBUG logging output.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    save = not args.dry_run
    now_utc = datetime.now(timezone.utc)

    # Calculate default weekly window if dates not provided
    end_date_str = args.end_date or now_utc.strftime("%Y-%m-%d")
    start_date_str = args.start_date or (now_utc - timedelta(days=7)).strftime("%Y-%m-%d")

    publisher_list: Optional[List[str]] = None
    if args.publishers:
        publisher_list = [p.strip() for p in args.publishers.split(",") if p.strip()]

    as_of_dt: Optional[datetime] = None
    if args.as_of:
        as_of_dt = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))

    logger.info("=" * 60)
    logger.info(f"BIM V3.0 Execution Mode: {args.mode.upper()}")
    logger.info(f"Save to BigQuery: {save} (Dry Run: {args.dry_run})")
    logger.info("=" * 60)

    total_website = 0
    total_telegram = 0
    total_classified = 0
    total_metrics = 0

    try:
        # 1. Website Ingestion
        if args.mode in ("all", "website"):
            logger.info(f"--- Running Website Ingestion ({start_date_str} to {end_date_str}) ---")
            website_records = ingest_website(
                start_date=start_date_str,
                end_date=end_date_str,
                publishers=publisher_list,
                save=save,
            )
            total_website = len(website_records)
            logger.info(f"Website Ingestion Complete: {total_website} placements processed.")

        # 2. Telegram Ingestion
        if args.mode in ("all", "telegram"):
            logger.info("--- Running Telegram MTProto Ingestion ---")
            known_articles = website_records if "website_records" in locals() else None
            telegram_records = ingest_telegram(
                save=save,
                known_website_articles=known_articles,
                start_date=start_date_str,
                end_date=end_date_str,
            )
            total_telegram = len(telegram_records)
            logger.info(f"Telegram Ingestion Complete: {total_telegram} sponsored posts processed.")

        # 3. Sponsor Classification
        if args.mode in ("all", "classify"):
            logger.info(f"--- Running Sponsor Classification (limit={args.limit}) ---")
            records_to_classify = None
            if args.dry_run and ("website_records" in locals() or "telegram_records" in locals()):
                records_to_classify = locals().get("website_records", []) + locals().get("telegram_records", [])
            classified_records = classify_pending(save=save, limit=args.limit, records=records_to_classify)
            total_classified = len(classified_records)
            logger.info(f"Classification Complete: {total_classified} records classified.")

        # 4. Telegram Performance Metrics Tracker
        if args.mode in ("all", "track-metrics"):
            logger.info("--- Running Telegram Metrics Tracker ---")
            posts_to_track = None
            if args.dry_run and "telegram_records" in locals():
                posts_to_track = locals().get("telegram_records", [])
            metric_records = track_metrics(as_of=as_of_dt, save=save, posts=posts_to_track)
            total_metrics = len(metric_records)
            logger.info(f"Metrics Tracking Complete: {total_metrics} checkpoint observations saved.")

        logger.info("=" * 60)
        logger.info("BIM V3.0 EXECUTION SUMMARY")
        logger.info(f"  Website Placements Ingested : {total_website}")
        logger.info(f"  Telegram Posts Ingested     : {total_telegram}")
        logger.info(f"  Records Classified          : {total_classified}")
        logger.info(f"  Metrics Observations Saved  : {total_metrics}")
        logger.info("=" * 60)
        return 0

    except Exception as e:
        logger.exception(f"Pipeline execution failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
