"""Configuration and constants for BIM Ingestion Pipeline."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

# Timezone: Asia/Singapore (UTC+8)
SGT_TZ = timezone(timedelta(hours=8))

# BigQuery Target Dataset & Table Constants
DEFAULT_PROJECT_ID = os.environ.get("GCP_PROJECT", "asiaone-generative-ai")
DEFAULT_DATASET_ID = os.environ.get("BQ_DATASET", "branded_content")
DEFAULT_SPONSORS_TABLE = os.environ.get("BQ_SPONSORS_TABLE", "sponsors")
DEFAULT_META_TABLE = os.environ.get("BQ_META_TABLE", "meta")
DEFAULT_AUDIT_LOG_TABLE = os.environ.get("BQ_AUDIT_LOG_TABLE", "ingestion_runs")
DEFAULT_RAW_DATASET_ID = os.environ.get("BQ_RAW_DATASET", "raw_ingestion")
DEFAULT_RAW_TELEGRAM_TABLE = os.environ.get("BQ_RAW_TELEGRAM_TABLE", "telegram_posts")

# Direct Apify API Token Environment Variable Name
APIFY_TOKEN_ENV_VAR = "APIFY_API_TOKEN"

# 9 Website Apify Task IDs
WEBSITE_TASKS = {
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

# Meta Ads Apify Task ID
META_TASK_ID = "BTfx84xdG8NwBy9q7"

# Telegram Apify Task ID
TELEGRAM_TASK_ID = "jkZK8AFBYBY74egxb"

# Expected BigQuery Table Columns
SPONSORS_COLUMNS = [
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
]

META_COLUMNS = [
    "record_id",
    "meta_ad_id",
    "page_name",
    "page_about",
    "display_format",
    "is_active",
    "publisher_platform",
    "spend_json",
    "reach_estimate_json",
    "apify_dataset_id",
    "apify_run_id",
    "apify_task_id",
    "apify_actor_id",
    "loaded_at",
    "source_raw_json",
    "last_seen_active_at",
    "inactive_detected_at",
]

SPONSORS_SCHEMA_SPEC = {
    "record_id": ("STRING", "REQUIRED"),
    "source_platform": ("STRING", "REPEATED"),
    "content_type": ("STRING", "NULLABLE"),
    "publisher": ("STRING", "NULLABLE"),
    "content_url": ("STRING", "NULLABLE"),
    "title": ("STRING", "NULLABLE"),
    "content_text": ("STRING", "NULLABLE"),
    "published_at": ("TIMESTAMP", "NULLABLE"),
    "published_end": ("TIMESTAMP", "NULLABLE"),
    "sponsors_raw": ("STRING", "REPEATED"),
    "media_urls": ("STRING", "REPEATED"),
    "scraped_at": ("TIMESTAMP", "NULLABLE"),
    "review_status": ("STRING", "NULLABLE"),
    "deleted_at": ("TIMESTAMP", "NULLABLE"),
    "deleted_by": ("STRING", "NULLABLE"),
    "deletion_reason": ("STRING", "NULLABLE"),
    "meta_details": ("RECORD", "NULLABLE"),
    "related_content": ("RECORD", "REPEATED"),
}

META_SCHEMA_SPEC = {
    "record_id": ("STRING", "REQUIRED"),
    "meta_ad_id": ("STRING", "NULLABLE"),
    "page_name": ("STRING", "NULLABLE"),
    "page_about": ("STRING", "NULLABLE"),
    "display_format": ("STRING", "NULLABLE"),
    "is_active": ("BOOLEAN", "NULLABLE"),
    "publisher_platform": ("STRING", "REPEATED"),
    "spend_json": ("STRING", "NULLABLE"),
    "reach_estimate_json": ("STRING", "NULLABLE"),
    "apify_dataset_id": ("STRING", "NULLABLE"),
    "apify_run_id": ("STRING", "NULLABLE"),
    "apify_task_id": ("STRING", "NULLABLE"),
    "apify_actor_id": ("STRING", "NULLABLE"),
    "loaded_at": ("TIMESTAMP", "NULLABLE"),
    "source_raw_json": ("STRING", "NULLABLE"),
    "last_seen_active_at": ("TIMESTAMP", "NULLABLE"),
    "inactive_detected_at": ("TIMESTAMP", "NULLABLE"),
}

RAW_TELEGRAM_SCHEMA_SPEC = {
    "post_id": ("STRING", "REQUIRED"),
    "channel": ("STRING", "NULLABLE"),
    "post_url": ("STRING", "NULLABLE"),
    "message_id": ("INTEGER", "NULLABLE"),
    "published_at": ("TIMESTAMP", "NULLABLE"),
    "text": ("STRING", "NULLABLE"),
    "views": ("INTEGER", "NULLABLE"),
    "forwards": ("INTEGER", "NULLABLE"),
    "reactions_count": ("INTEGER", "NULLABLE"),
    "media_urls": ("STRING", "REPEATED"),
    "raw_data": ("JSON", "NULLABLE"),
    "apify_task_id": ("STRING", "NULLABLE"),
    "apify_run_id": ("STRING", "NULLABLE"),
    "apify_dataset_id": ("STRING", "NULLABLE"),
    "loaded_at": ("TIMESTAMP", "REQUIRED"),
}

AUDIT_LOG_SCHEMA_SPEC = {
    "pipeline_run_id": ("STRING", "REQUIRED"),
    "mode": ("STRING", "NULLABLE"),
    "window_start": ("TIMESTAMP", "NULLABLE"),
    "window_end": ("TIMESTAMP", "NULLABLE"),
    "meta_window_start": ("TIMESTAMP", "NULLABLE"),
    "meta_window_end": ("TIMESTAMP", "NULLABLE"),
    "website_stats_json": ("JSON", "NULLABLE"),
    "meta_stats_json": ("JSON", "NULLABLE"),
    "telegram_stats_json": ("JSON", "NULLABLE"),
    "status": ("STRING", "NULLABLE"),
    "started_at": ("TIMESTAMP", "NULLABLE"),
    "completed_at": ("TIMESTAMP", "NULLABLE"),
    "error_message": ("STRING", "NULLABLE"),
    "apify_runs_json": ("JSON", "NULLABLE"),
    "workflow_execution_id": ("STRING", "NULLABLE"),
    "execution_type": ("STRING", "NULLABLE"),
    "telemetry_json": ("JSON", "NULLABLE"),
}

PUBLISHER_ALIASES = {
    "thestraitstimes": "The Straits Times",
    "straitstimes": "The Straits Times",
    "thebusinesstimes": "The Business Times",
    "businesstimes": "The Business Times",
    "biztimes": "The Business Times",
    "cna": "CNA",
    "cnatoday": "CNA",
    "channelnewsasia": "CNA",
    "mustsharenews": "MustShareNews",
    "mustsharenewscom": "MustShareNews",
    "msnews": "MustShareNews",
    "asiaone": "AsiaOne",
    "asiaonecom": "AsiaOne",
    "ricemedia": "RICE Media",
    "rice": "RICE Media",
    "mothership": "Mothership",
    "mothershipsg": "Mothership",
    "8days": "8days",
    "8dayssg": "8days",
    "8dayssingapore": "8days",
    "eightdays": "8days",
    "eight_days": "8days",
    "8_days": "8days",
    "vulcanpost": "Vulcan Post",
}


def clean_string(value: Any) -> str | None:
    """Return stripped string or None if empty/invalid."""
    if value is None:
        return None
    if isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    return text or None


def normalized_name_key(value: Any) -> str:
    """Casefold and strip punctuation for alias lookup."""
    text = clean_string(value) or ""
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def canonical_publisher(value: Any) -> str | None:
    """Resolve publisher string or alias to canonical name."""
    return PUBLISHER_ALIASES.get(normalized_name_key(value))


def first_string(*values: Any) -> str | None:
    """Return the first non-empty string."""
    for value in values:
        text = clean_string(value)
        if text is not None:
            return text
    return None


def first_list_string(value: Any) -> str | None:
    """Return the first non-empty string element from a list."""
    if not isinstance(value, list):
        return None
    for item in value:
        text = clean_string(item)
        if text:
            return text
    return None


def normalized_platforms(value: Any) -> list[str]:
    """Normalize publisher_platform list."""
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    seen: set[str] = set()

    for item in values:
        platform = clean_string(item)
        if platform is None:
            continue
        platform = platform.casefold()
        if platform not in seen:
            seen.add(platform)
            result.append(platform)

    return result


def parse_timestamp(value: Any) -> datetime | None:
    """Parse string/number/datetime to UTC datetime object."""
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 10_000_000_000:
            seconds /= 1000
        dt = datetime.fromtimestamp(seconds, tz=timezone.utc)
    else:
        text = str(value).strip()
        if not text:
            return None
        if re.fullmatch(r"\d+(?:\.\d+)?", text):
            return parse_timestamp(float(text))
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in (
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M:%S%z",
                "%Y-%m-%d",
                "%Y/%m/%d",
            ):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)

    return dt


def to_utc_iso(value: Any) -> str | None:
    """Convert timestamp value to UTC ISO-8601 string."""
    dt = parse_timestamp(value)
    if dt is None:
        return None
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_sponsors_raw(value: Any) -> list[str]:
    """Normalize sponsors_raw input (string, list, or None) to list of strings."""
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        text = str(value).strip()
        if not text:
            return []
        if " | " in text:
            raw_items = text.split(" | ")
        elif "|" in text and not text.startswith("http"):
            raw_items = text.split("|")
        else:
            raw_items = [text]

    result: list[str] = []
    seen: set[str] = set()

    for item in raw_items:
        if item is None:
            continue
        cleaned = str(item).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)

    return result
