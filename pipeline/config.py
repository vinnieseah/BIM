"""
BIM V3.0 Unified Configuration.
Provides centralized settings for database, Telegram MTProto API, Gemini AI,
website publisher scrapers, and metrics tracking checkpoints.
"""
from __future__ import annotations

import os
from datetime import timedelta, timezone
from typing import Dict, List, Optional

# Singapore Time (UTC+8)
SGT_TZ = timezone(timedelta(hours=8))

# BigQuery Project & Datasets
GCP_PROJECT = os.environ.get("GCP_PROJECT", "asiaone-generative-ai")
BQ_DATASET = os.environ.get("BQ_DATASET", "branded_content")
BQ_RAW_DATASET = os.environ.get("BQ_RAW_DATASET", "raw_ingestion")

# BigQuery Tables (5 Core Production Tables)
BQ_SPONSORS_TABLE = os.environ.get("BQ_SPONSORS_TABLE", "sponsors")
BQ_INDUSTRY_OUTPUT_TABLE = os.environ.get("BQ_INDUSTRY_OUTPUT_TABLE", "sponsors")
BQ_METRICS_TABLE = os.environ.get("BQ_METRICS_TABLE", "telegram_metrics")
BQ_TELEGRAM_METRICS_TABLE = BQ_METRICS_TABLE
BQ_DICTIONARY_TABLE = os.environ.get("BQ_DICTIONARY_TABLE", "dictionary")
BQ_TELEGRAM_POSTS_TABLE = os.environ.get("BQ_TELEGRAM_POSTS_TABLE", "telegram_posts")
BQ_OPERATIONS_LOG_TABLE = os.environ.get("BQ_OPERATIONS_LOG_TABLE", "operations_log")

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
    "cnalatest": "CNA",
    "asiaonecom": "AsiaOne",
    "mustsharenews": "MustShareNews",
    "ricemedia": "RICE Media",
    "TheStraitsTimes": "The Straits Times",
}

# Immutable Telegram Channel IDs (channel_username -> channel_id)
TELEGRAM_CHANNEL_IDS: Dict[str, int] = {
    "mothershipsg": 1123464890,
    "eight_days": 1462445864,
    "BizTimes": 1194346770,
    "vulcanpost": 1145904591,
    "cnalatest": 1395859122,
    "asiaonecom": 1246406601,
    "mustsharenews": 1339875051,
    "ricemedia": 1286394806,
    "TheStraitsTimes": 1078243199,
}

# Channel ID to Publisher mapping
TELEGRAM_ID_TO_PUBLISHER: Dict[int, str] = {
    1123464890: "Mothership",
    1462445864: "8days",
    1194346770: "The Business Times",
    1145904591: "Vulcan Post",
    1395859122: "CNA",
    1246406601: "AsiaOne",
    1339875051: "MustShareNews",
    1286394806: "RICE Media",
    1078243199: "The Straits Times",
}

# Apify API Token Configuration
APIFY_TOKEN_ENV_VAR = "APIFY_API_TOKEN"
APIFY_API_TOKEN = (os.environ.get("APIFY_API_TOKEN") or os.environ.get("APIFY_TOKEN") or "").strip()

# 9 Supported Website Publishers & Corresponding Apify Task IDs
WEBSITE_TASKS: Dict[str, str] = {
    "MustShareNews": "IXc0ficj4uThrBowZ",
    "CNA": "I7qAsUsYyqFWdBOGJ",
    "RICE Media": "jgkftmj3hDbb5yMdm",
    "Vulcan Post": "YxzEQWtFTXneM6sXf",
    "Mothership": "4BHeBskW8JOoxF7YF",
    "8days": "vQpzaO7koD1lxfaWC",
    "AsiaOne": "VTIWQU5xhIia3D0xG",
    "The Business Times": "RC1gMGda9XqvgsnKH",
    "The Straits Times": "VmkYTRhKWXq0v4CIQ",
}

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

# Standard BigQuery branded_content.sponsors Table Columns (Consolidated)
SPONSORS_COLUMNS: List[str] = [
    "record_id",
    "source_platform",
    "content_type",
    "publisher",
    "content_url",
    "title",
    "content_text",
    "published_at",
    "published_end",
    "sponsors_raw",
    "media_urls",
    "scraped_at",
    "resolved_sponsor_id",
    "normalized_sponsor",
    "final_industry",
    "confidence_score",
    "review_flag",
    "method",
    "resolution_status",
    "classified_at",
    "classifications",
]

# Canonical Publisher Registry & Alias Mapping (Strict Contract)
CANONICAL_PUBLISHERS: Dict[str, str] = {
    "asiaone": "AsiaOne",
    "asiaonecom": "AsiaOne",
    "mothership": "Mothership",
    "mothershipsg": "Mothership",
    "cna": "CNA",
    "cna_news": "CNA",
    "cnalatest": "CNA",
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
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")

# Metrics Tracking Checkpoints
TRACKING_INTERVALS: List[str] = ["1h", "3h", "8h", "24h", "48h"]
TRACKING_INTERVAL_HOURS: Dict[str, int] = {
    "1h": 1,
    "3h": 3,
    "8h": 8,
    "24h": 24,
    "48h": 48,
}
