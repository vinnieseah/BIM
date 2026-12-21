"""
BIM V3.0 Unified Configuration.
Provides centralized settings for database, Telegram MTProto API, Gemini AI,
website publisher scrapers, and metrics tracking checkpoints.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List

# Singapore Time (UTC+8)
SGT_TZ = timezone(timedelta(hours=8))

# BigQuery Project & Datasets
GCP_PROJECT = os.environ.get("GCP_PROJECT", "asiaone-generative-ai")
BQ_DATASET = os.environ.get("BQ_DATASET", "branded_content")
BQ_RAW_DATASET = os.environ.get("BQ_RAW_DATASET", "raw_ingestion")

# BigQuery Tables
BQ_SPONSORS_TABLE = os.environ.get("BQ_SPONSORS_TABLE", "sponsors")
BQ_INDUSTRY_OUTPUT_TABLE = os.environ.get("BQ_INDUSTRY_OUTPUT_TABLE", "industry_output")
BQ_METRICS_TABLE = os.environ.get("BQ_METRICS_TABLE", "sponsored_post_metrics")
BQ_DICTIONARY_TABLE = os.environ.get("BQ_DICTIONARY_TABLE", "dictionary")
BQ_TELEGRAM_POSTS_TABLE = os.environ.get("BQ_TELEGRAM_POSTS_TABLE", "telegram_posts")

# Telegram MTProto Credentials (loaded from environment or .env)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

TELEGRAM_API_ID = int(os.environ.get("TELEGRAM_API_ID", "0"))
TELEGRAM_API_HASH = os.environ.get("TELEGRAM_API_HASH", "")
TELEGRAM_SESSION_STRING = os.environ.get("TELEGRAM_SESSION_STRING", "")

# Configured Telegram Channels (channel_username -> publisher_name)
CONFIGURED_TELEGRAM_CHANNELS: Dict[str, str] = {
    "mothershipsg": "Mothership",
    "eight_days": "8days",
    "BizTimes": "The Business Times",
    "vulcanpost": "Vulcan Post",
    "cna_news": "CNA",
    "asiaonecom": "AsiaOne",
    "mustsharenews": "MustShareNews",
    "ricemedia": "RICE Media",
    "TheStraitsTimes": "The Straits Times",
}

# 9 Supported Website Publishers
WEBSITE_PUBLISHERS: List[str] = [
    "AsiaOne",
    "Mothership",
    "CNA",
    "The Straits Times",
    "The Business Times",
    "MustShareNews",
    "RICE Media",
    "Vulcan Post",
    "8days",
]

# Canonical Publisher Registry & Alias Mapping (Strict Contract)
CANONICAL_PUBLISHERS: Dict[str, str] = {
    "asiaone": "AsiaOne",
    "asiaonecom": "AsiaOne",
    "mothership": "Mothership",
    "mothershipsg": "Mothership",
    "cna": "CNA",
    "cna_news": "CNA",
    "channelnewsasia": "CNA",
    "the straits times": "The Straits Times",
    "thestraitstimes": "The Straits Times",
    "straits times": "The Straits Times",
    "the business times": "The Business Times",
    "biztimes": "The Business Times",
    "business times": "The Business Times",
    "mustsharenews": "MustShareNews",
    "must share news": "MustShareNews",
    "ms news": "MustShareNews",
    "msnews": "MustShareNews",
    "rice media": "RICE Media",
    "ricemedia": "RICE Media",
    "rice": "RICE Media",
    "vulcan post": "Vulcan Post",
    "vulcanpost": "Vulcan Post",
    "8days": "8days",
    "eight_days": "8days",
    "eightdays": "8days",
}


def normalize_publisher(name: Optional[str]) -> Optional[str]:
    """
    Maps any publisher alias to one of the exactly 9 canonical publishers.
    Returns None (quarantined) if unmapped.
    """
    if not name:
        return None
    clean = str(name).strip().lower()
    return CANONICAL_PUBLISHERS.get(clean)


# AI Classifier & Grounding Settings
VERTEX_LOCATION = os.environ.get("VERTEX_LOCATION", "asia-southeast1")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

# Metrics Tracking Checkpoints
TRACKING_INTERVALS: List[str] = ["1h", "3h", "8h", "24h", "48h"]
TRACKING_INTERVAL_HOURS: Dict[str, int] = {
    "1h": 1,
    "3h": 3,
    "8h": 8,
    "24h": 24,
    "48h": 48,
}
