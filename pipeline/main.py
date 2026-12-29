"""
BIM V3.0 Unified Pipeline CLI Entry Point.

Supports single-entry orchestration across all pipeline phases:
    python -m pipeline.main --mode=website --start-date=2026-12-14 --end-date=2026-12-21
    python -m pipeline.main --mode=telegram --channel=mothershipsg
    python -m pipeline.main --mode=classify --limit=100
    python -m pipeline.main --mode=campaigns
    python -m pipeline.main --mode=track-telegram
    python -m pipeline.main --mode=audit-telegram --start-date=2026-01-01 --end-date=2026-12-21
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pipeline import config
from pipeline.classifier.campaigns import run_campaign_clustering
from pipeline.classifier.classify import classify_pending
from pipeline.database import get_bigquery_client, log_operation_event
from pipeline.ingestion.telegram import ingest_telegram, process_raw_posts
from pipeline.ingestion.website import ingest_website
from pipeline.tracking.telegram import track_telegram_metrics

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bim.main")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BIM V3.0 Unified Sponsored Content Intelligence Pipeline CLI"
    )
    parser.add_argument(
        "--mode",
        choices=["all", "weekly", "website", "telegram", "classify", "campaigns", "track-telegram", "audit-telegram"],
        default="all",
        help="Pipeline execution mode (default: all)",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="Start date (YYYY-MM-DD or ISO format). Defaults to 7 days ago (or earliest historical date for audit).",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="End date (YYYY-MM-DD or ISO format). Defaults to today.",
    )
    parser.add_argument(
        "--publishers",
        type=str,
        default=None,
        help="Comma-separated publisher filter (e.g. 'AsiaOne,Mothership'). Defaults to all 9.",
    )
    parser.add_argument(
        "--channel",
        type=str,
        default=None,
        help="Target Telegram channel username (e.g. 'mothershipsg').",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Run transformations without writing to BigQuery.",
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


def audit_historical_telegram(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    channel: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Read-only historical Telegram audit:
    Compares BigQuery historical sponsored records against raw messages and evaluates
    detection accuracy (precision, recall, missing advertorials, false positives, sponsor extraction).
    """
    bq = get_bigquery_client()
    logger.info("=" * 60)
    logger.info("RUNNING READ-ONLY HISTORICAL TELEGRAM AUDIT")
    logger.info("=" * 60)

    start_clause = f"AND published_at >= '{start_date} 00:00:00+08'" if start_date else ""
    end_clause = f"AND published_at < '{end_date} 00:00:00+08'" if end_date else ""
    chan_raw_clause = f"AND LOWER(channel) = '{channel.lower()}'" if channel else ""
    chan_pub_clause = f"AND LOWER(publisher) = '{channel.lower()}'" if channel else ""

    # 1. Fetch raw messages from raw_ingestion
    raw_query = f"""
    SELECT channel, message_id, text, published_at, views, forwards, reactions_count AS reactions, post_url
    FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
    WHERE text IS NOT NULL AND TRIM(text) != ''
      {start_clause} {end_clause} {chan_raw_clause}
    ORDER BY published_at
    """
    raw_posts = [dict(r) for r in bq.query(raw_query).result()]
    logger.info(f"Loaded {len(raw_posts)} raw Telegram posts for audit.")

    # 2. Fetch existing BigQuery production records
    bq_query = f"""
    SELECT record_id, publisher, content_url, title, content_text, published_at,
           sponsors_raw, sponsorship_evidence, native_post_id
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`
    WHERE 'telegram' IN UNNEST(source_platform)
      AND deleted_at IS NULL
      {start_clause} {end_clause} {chan_pub_clause}
    ORDER BY published_at
    """
    bq_records = [dict(r) for r in bq.query(bq_query).result()]
    logger.info(f"Loaded {len(bq_records)} production BigQuery Telegram records for comparison.")

    # 3. Process raw posts through new sponsor_detection engine
    detected_records = process_raw_posts(raw_posts)
    logger.info(f"New pipeline detected {len(detected_records)} sponsored Telegram posts from raw messages.")

    detected_ids = {r["record_id"]: r for r in detected_records}
    bq_ids = {r["record_id"]: r for r in bq_records}

    matched = [rid for rid in bq_ids if rid in detected_ids]
    missing_in_bq = [rid for rid in detected_ids if rid not in bq_ids]
    unmatched_in_new = [rid for rid in bq_ids if rid not in detected_ids]

    logger.info(f"Matched in both: {len(matched)}")
    logger.info(f"Detected by new pipeline but missing in historical BigQuery: {len(missing_in_bq)}")
    logger.info(f"In historical BigQuery but skipped by new pipeline: {len(unmatched_in_new)}")

    return {
        "raw_posts_count": len(raw_posts),
        "bq_records_count": len(bq_records),
        "detected_count": len(detected_records),
        "matched_count": len(matched),
        "missing_in_bq": [detected_ids[rid] for rid in missing_in_bq],
        "unmatched_in_new": [bq_ids[rid] for rid in unmatched_in_new],
    }


def main() -> int:
    args = parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    save = not args.dry_run
    now_utc = datetime.now(timezone.utc)

    end_date_str = args.end_date or now_utc.strftime("%Y-%m-%d")
    start_date_str = args.start_date or (now_utc - timedelta(days=2)).strftime("%Y-%m-%d")

    publisher_list: Optional[List[str]] = None
    if args.publishers:
        publisher_list = [p.strip() for p in args.publishers.split(",") if p.strip()]

    as_of_dt: Optional[datetime] = None
    if args.as_of:
        as_of_dt = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))

    logger.info("=" * 60)
    logger.info(f"BIM V3.0 Unified CLI Mode: {args.mode.upper()}")
    logger.info(f"Save to BigQuery: {save} (Dry Run: {args.dry_run})")
    logger.info("=" * 60)

    try:
        if args.mode == "audit-telegram":
            audit_historical_telegram(
                start_date=args.start_date,
                end_date=args.end_date,
                channel=args.channel,
            )
            return 0

        total_website = 0
        total_telegram = 0
        total_classified = 0
        total_campaigns = 0
        total_metrics = 0

        # 1. Website Ingestion
        if args.mode in ("all", "weekly", "website"):
            logger.info(f"--- Running Website Ingestion ({start_date_str} to {end_date_str}) ---")
            website_records = ingest_website(
                start_date=start_date_str,
                end_date=end_date_str,
                publishers=publisher_list,
                save=save,
            )
            total_website = len(website_records)

        # 2. Telegram Ingestion (Reserved for explicit single-shot runs; continuous ingestion is owned 24/7 by Linux VM worker)
        if args.mode in ("telegram",):
            logger.info("--- Running Standalone Telegram MTProto Ingestion ---")
            known_articles = website_records if "website_records" in locals() else None
            telegram_records = ingest_telegram(
                save=save,
                known_website_articles=known_articles,
                start_date=start_date_str,
                end_date=end_date_str,
                channel=args.channel,
            )
            total_telegram = len(telegram_records)

        # 3. Sponsor Classification
        if args.mode in ("all", "classify"):
            logger.info(f"--- Running Sponsor Classification (limit={args.limit}) ---")
            records_to_classify = None
            if args.dry_run and ("website_records" in locals() or "telegram_records" in locals()):
                records_to_classify = locals().get("website_records", []) + locals().get("telegram_records", [])
            classified_records = classify_pending(save=save, limit=args.limit, records=records_to_classify)
            total_classified = len(classified_records)

        # 4. Campaign & Commercial Package Clustering
        if args.mode in ("all", "campaigns"):
            logger.info("--- Running Campaign & Package Clustering ---")
            total_campaigns = run_campaign_clustering(save=save)

        # 5. Telegram Performance Metrics Tracking
        if args.mode in ("all", "track-telegram"):
            logger.info("--- Running Telegram Metrics Tracker ---")
            posts_to_track = None
            if args.dry_run and "telegram_records" in locals():
                posts_to_track = locals().get("telegram_records", [])
            metric_records = track_telegram_metrics(as_of=as_of_dt, save=save, posts=posts_to_track)
            total_metrics = len(metric_records)

        logger.info("=" * 60)
        logger.info("BIM V3.0 PIPELINE EXECUTION SUMMARY")
        logger.info(f"  Website Placements Ingested : {total_website}")
        logger.info(f"  Telegram Posts Ingested     : {total_telegram}")
        logger.info(f"  Records Classified          : {total_classified}")
        logger.info(f"  Campaigns/Packages Clustered: {total_campaigns}")
        logger.info(f"  Metrics Observations Saved  : {total_metrics}")
        logger.info("=" * 60)

        if save:
            log_operation_event(
                event_type="ingestion_run",
                status="SUCCESS",
                actor="pipeline",
                details={
                    "mode": args.mode,
                    "website_stats": {"added": total_website},
                    "telegram_stats": {"added": total_telegram},
                    "classified": total_classified,
                    "campaigns": total_campaigns,
                    "metrics": total_metrics,
                },
            )
        return 0

    except Exception as e:
        logger.exception(f"Pipeline execution failed: {e}")
        if save:
            log_operation_event(
                event_type="ingestion_run",
                status="FAILED",
                actor="pipeline",
                details={"mode": args.mode, "error_message": str(e)},
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
