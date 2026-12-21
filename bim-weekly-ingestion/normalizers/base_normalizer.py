"""
Common Base Normalizer and Normalized Content Schema for BIM Ingestion Pipeline.

Provides a unified content representation across all existing (Website, Telegram)
and future (Instagram, TikTok, Facebook) content sources, ensuring new channels
can be integrated without modifying the core classification pipeline or downstream schemas.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
import urllib.parse
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


# Canonical Supported Platforms in BIM V3.0
SUPPORTED_PLATFORMS = {
    "website": "Website",
    "telegram": "Telegram",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "facebook": "Facebook",
}

# Canonical Supported Content Formats
SUPPORTED_CONTENT_FORMATS = {
    "article": "Article",
    "sponsored_article": "Article",
    "post": "Post",
    "telegram_post": "Post",
    "social_post": "Post",
    "video": "Video",
    "reel": "Video",
    "tiktok_video": "Video",
    "image": "Image",
    "carousel": "Carousel",
}

# Standardized column names for BigQuery branded_content.sponsors
SPONSORED_CONTENT_COLUMNS = [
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
    "native_post_id",
    "native_url",
    "author_id",
    "author_name",
    "sponsorship_evidence",
    "disclosure_type",
    "campaign_id",
    "package_id",
    "related_content",
]


@dataclass
class NormalizedContentItem:
    """Canonical representation of a single sponsored content item."""

    record_id: str
    source_platform: List[str]
    content_type: str
    publisher: str
    content_url: str
    title: str
    content_text: str
    published_at: Optional[str] = None
    published_end: Optional[str] = None
    sponsors_raw: List[str] = field(default_factory=list)
    media_urls: List[str] = field(default_factory=list)
    scraped_at: Optional[str] = None
    native_post_id: Optional[str] = None
    native_url: Optional[str] = None
    author_id: Optional[str] = None
    author_name: Optional[str] = None
    sponsorship_evidence: Optional[str] = None
    disclosure_type: Optional[str] = None
    campaign_id: Optional[str] = None  # Nullable
    package_id: Optional[str] = None   # Nullable
    related_content: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary matching BigQuery table schema."""
        d = asdict(self)
        # Ensure list fields are lists
        d["source_platform"] = list(d.get("source_platform") or [])
        d["sponsors_raw"] = list(d.get("sponsors_raw") or [])
        d["media_urls"] = list(d.get("media_urls") or [])
        d["related_content"] = list(d.get("related_content") or [])
        return d


class BaseNormalizer(ABC):
    """Abstract base normalizer defining contract for all content channels."""

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """Return lowercase canonical platform name ('website', 'telegram', 'instagram', etc.)."""
        ...

    @abstractmethod
    def normalize(self, raw_item: Dict[str, Any], **kwargs: Any) -> Optional[NormalizedContentItem]:
        """Transform a single raw ingested item into NormalizedContentItem or None if skipped/rejected."""
        ...

    def normalize_batch(
        self, raw_items: List[Dict[str, Any]], **kwargs: Any
    ) -> List[NormalizedContentItem]:
        """Normalize a collection of items, filtering out None results."""
        results: List[NormalizedContentItem] = []
        for item in raw_items:
            try:
                norm = self.normalize(item, **kwargs)
                if norm is not None:
                    results.append(norm)
            except Exception:
                continue
        return results

    @staticmethod
    def clean_text(value: Any) -> str:
        """Clean and normalize unicode text, strip HTML entities and excess whitespace."""
        if value is None:
            return ""
        text = str(value)
        text = html.unescape(text)
        text = unicodedata.normalize("NFKC", text)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def parse_timestamp(value: Any) -> Optional[datetime]:
        """Parse arbitrary timestamp formats to UTC datetime."""
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, (int, float)):
            sec = float(value)
            if sec > 10_000_000_000:
                sec /= 1000
            dt = datetime.fromtimestamp(sec, tz=timezone.utc)
        else:
            raw = str(value).strip()
            if not raw:
                return None
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                for fmt in (
                    "%Y-%m-%d %H:%M:%S",
                    "%Y-%m-%d %H:%M:%S%z",
                    "%Y-%m-%d",
                    "%Y/%m/%d",
                ):
                    try:
                        dt = datetime.strptime(raw, fmt)
                        break
                    except ValueError:
                        continue
                else:
                    return None

        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    @classmethod
    def to_utc_iso(cls, value: Any) -> Optional[str]:
        """Convert timestamp to UTC ISO 8601 string."""
        dt = cls.parse_timestamp(value)
        if dt is None:
            return None
        return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    @classmethod
    def canonicalize_url(cls, url: str) -> str:
        """Strip tracking parameters, fragments, and trailing slashes for stable identity."""
        clean = cls.clean_text(url)
        if not clean:
            return ""
        try:
            parsed = urllib.parse.urlsplit(clean)
            qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
            filtered_qs = [
                (k, v)
                for k, v in qs
                if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref", "mc_eid", "igshid"))
            ]
            new_query = urllib.parse.urlencode(filtered_qs)
            norm_path = parsed.path.rstrip("/") if parsed.path != "/" else "/"
            netloc = parsed.netloc.lower()
            if netloc.startswith("www."):
                netloc = netloc[4:]
            return urllib.parse.urlunsplit(
                (parsed.scheme.lower() or "https", netloc, norm_path, new_query, "")
            )
        except Exception:
            return clean.split("?")[0].rstrip("/")

    @staticmethod
    def generate_record_id(prefix: str, *key_parts: Any) -> str:
        """Generate deterministic 16-char hex record_id from key parts."""
        clean_prefix = re.sub(r"[^a-z0-9]", "", prefix.lower())
        seed = "||".join(str(p or "").strip() for p in key_parts)
        h = hashlib.sha256(seed.encode("utf-8", errors="ignore")).hexdigest()[:16]
        return f"{clean_prefix}_{h}"
