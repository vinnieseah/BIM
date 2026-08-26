"""
Telegram Sponsored-Content Filter and Normalizer.

Reuses the production normalizer logic from media_1786957708086.py.
Target schema:
    record_id       STRING REQUIRED (telegram_XXXXXXXXXXXXXXXX)
    source_platform ARRAY<STRING>
    content_type    STRING NULLABLE
    publisher       STRING NULLABLE
    content_url     STRING NULLABLE
    title           STRING NULLABLE
    content_text    STRING NULLABLE
    published_at    TIMESTAMP NULLABLE
    published_end   TIMESTAMP NULLABLE
    sponsors_raw    ARRAY<STRING>
    media_urls      ARRAY<STRING>
    scraped_at      TIMESTAMP NULLABLE
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

OUTPUT_COLUMNS = [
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

PUBLISHER_MAP = {
    "Mothership": "Mothership",
    "MS News": "MustShareNews",
    "The Business Times": "The Business Times",
    "AsiaOne.com": "AsiaOne",
    "The Straits Times": "The Straits Times",
    "8days": "8days",
    "Vulcan Post": "Vulcan Post",
    "RICE": "RICE Media",
}

TELEGRAM_HANDLES = {
    "Mothership": "mothershipsg",
    "MS News": "mustsharenews",
    "The Business Times": "BizTimes",
    "AsiaOne.com": "asiaonecom",
    "The Straits Times": "TheStraitsTimes",
    "8days": "eight_days",
    "Vulcan Post": "vulcanpost",
    "RICE": "RiceMedia",
}

URL_RE = re.compile(
    r"""(?ix)
    \b(
        https?://[^\s<>"'\\]\)]+
        |
        (?:www\.)?
        (?:bt\.sg|str\.sg|asia1\.news|tsl\.to|bit\.ly|
           vulcanpost\.com|8days\.sg|peatix\.com|
           [a-z0-9.-]+\.peatix\.com)
        /[^\s<>"'\\]\)]*
    )
    """
)


def clean_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    return text or None


def normalize_for_matching(value: Any) -> str:
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text)
    return (
        text.replace("\u2060", " ")
        .replace("\u200b", " ")
        .replace("\ufeff", " ")
    )


def collapsed_casefold(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def to_utc_iso(value: Any) -> str | None:
    if value is None or value == "":
        return None

    text = str(value).strip()
    if not text:
        return None

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    return parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def stable_record_id(source_id: Any, message_id: Any) -> str:
    """Generate a deterministic 16-digit numeric Telegram record ID with prefix telegram_."""
    identity = f"telegram:{source_id}:{message_id}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    numeric_id = int(digest, 16) % (10**16)
    return f"telegram_{numeric_id:016d}"


def clean_url(url: str) -> str:
    url = url.strip().rstrip(".,;:!?")
    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
        url = "https://" + url
    return url


def extract_urls(text: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()

    for match in URL_RE.finditer(text or ""):
        url = clean_url(match.group(1))
        if url not in seen:
            seen.add(url)
            result.append(url)

    return result


def telegram_post_url(source_name: str, message_id: Any) -> str | None:
    handle = TELEGRAM_HANDLES.get(source_name)
    if not handle or message_id is None:
        return None
    return f"https://t.me/{handle}/{message_id}"


def classify_sponsored(row: dict[str, Any]) -> str | None:
    source = str(row.get("source_name") or "").strip()
    text = normalize_for_matching(row.get("text"))
    folded = collapsed_casefold(text)

    if source == "Mothership":
        if re.search(r"\[\s*ad\s*\]", text, flags=re.IGNORECASE):
            return "mothership_[ad]"
        return None

    if source == "MS News":
        if "this post was brought to you in collaboration with" in folded:
            return "msnews_brought_to_you_in_collaboration"
        return None

    if source == "The Business Times":
        if "brought to you by" in folded:
            return "bt_brought_to_you_by"
        if "produced in collaboration with" in folded:
            return "bt_produced_in_collaboration"
        return None

    if source == "AsiaOne.com":
        if "brought to you by" in folded:
            return "asiaone_brought_to_you_by"
        if "this post is in partnership with" in folded:
            return "asiaone_post_in_partnership"
        return None

    if source == "The Straits Times":
        if re.search(r"(?im)^[^\S\r\n]*sponsored[^\S\r\n]*$", text):
            return "st_sponsored_label"
        return None

    if source == "8days":
        urls = extract_urls(text)
        if any("-advertorial-" in url.casefold() for url in urls):
            return "8days_advertorial_url"
        return None

    if source == "Vulcan Post":
        if re.search(
            r"\[\s*this\s+is\s+a\s+(?:sponsored|spnosored)\s+article\b",
            text,
            flags=re.IGNORECASE,
        ):
            return "vulcan_sponsored_article"
        return None

    if source == "RICE":
        if "brought to you in collaboration with" in folded:
            return "rice_brought_to_you_in_collaboration"
        if "this video will be produced in collaboration with" in folded:
            return "rice_video_produced_in_collaboration"
        if "this video is brought to you in collaboration with" in folded:
            return "rice_video_brought_to_you_in_collaboration"
        if re.search(r"(?im)^[^\S\r\n]*in\s+collaboration\s+with\b", text):
            return "rice_in_collaboration_line"
        if "presented by" in folded:
            return "rice_presented_by"
        if "powered by" in folded:
            return "rice_powered_by"
        if "supported by" in folded:
            return "rice_supported_by"
        if re.search(r"\brice\s+is\s+partnering\s+with\b", folded):
            return "rice_partnering_with"
        return None

    return None


def extract_sponsored_segment(source_name: str, text: str, match_reason: str) -> str:
    if source_name != "The Straits Times":
        return text.strip()

    match = re.search(
        r"(?ims)^[^\S\r\n]*sponsored[^\S\r\n]*\r?\n(?P<body>.*?)(?="
        r"\r?\n[^\S\r\n]*stay\s+in\s+the\s+know\b|\Z)",
        text,
    )
    if match:
        return match.group("body").strip()
    return text.strip()


def clean_sponsor_name(value: str | None) -> str | None:
    if value is None:
        return None
    sponsor = html.unescape(normalize_for_matching(value))
    sponsor = re.sub(r"\s+", " ", sponsor).strip()
    sponsor = sponsor.strip(" \t\r\n.,;:![]{}\"'“”‘’")
    sponsor = re.sub(r"(?i)^the\s+", "", sponsor).strip()
    sponsor = re.sub(
        r"(?i)\s+(?:through|read more|learn more|find out more)\b.*$",
        "",
        sponsor,
    ).strip()
    sponsor = sponsor.rstrip(" .,:;!")
    if not sponsor or len(sponsor) > 180:
        return None
    return sponsor


def unique_sponsors(values: list[str | None]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    publisher_names = {
        "rice", "rice media", "mothership", "8days", "asiaone", "asiaone.com",
        "the business times", "the straits times", "mustsharenews", "ms news",
        "vulcan post",
    }
    for value in values:
        sponsor = clean_sponsor_name(value)
        if not sponsor:
            continue
        if sponsor.casefold() in publisher_names:
            continue
        key = sponsor.casefold()
        if key not in seen:
            seen.add(key)
            result.append(sponsor)
    return result


def explicit_sponsor_from_telegram(source_name: str, full_text: str) -> tuple[str | None, str]:
    text = normalize_for_matching(full_text)
    sponsors: list[str | None] = []

    if source_name == "MS News":
        m = re.search(
            r"(?im)this\s+post\s+was\s+brought\s+to\s+you\s+in\s+"
            r"collaboration\s+with\s+(?P<sponsor>[^\r\n]+)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

    elif source_name == "The Business Times":
        patterns = (
            r"(?im)^[^\S\r\n]*(?:this\s+episode\s+is\s+)?"
            r"brought\s+to\s+you\s+by\s+(?P<sponsor>[^\r\n]+)",
            r"(?im)^[^\S\r\n]*(?:this\s+episode\s+is\s+)?"
            r"produced\s+in\s+collaboration\s+with\s+(?P<sponsor>[^\r\n]+)",
        )
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                sponsors.append(m.group("sponsor"))
                break

    elif source_name == "AsiaOne.com":
        patterns = (
            r"(?im)this\s+post\s+is\s+brought\s+to\s+you\s+by\s+"
            r"(?P<sponsor>[^\r\n]+)",
            r"(?im)this\s+post\s+is\s+in\s+partnership\s+with\s+"
            r"(?P<sponsor>[^\r\n]+)",
        )
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                sponsors.append(m.group("sponsor"))
                break

    elif source_name == "The Straits Times":
        m = re.search(
            r"(?i)\bsubscribe\s+to\s+(?P<sponsor>.+?)(?:['’]s)\s+telegram\s+channel\b",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

    elif source_name == "Vulcan Post":
        m = re.search(
            r"(?i)\[\s*this\s+is\s+a\s+(?:sponsored|spnosored)\s+article"
            r"(?:\s+written\s+in\s+collaboration\s+with|\s+with)\s+"
            r"(?P<sponsor>[^\]\r\n]+)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

    elif source_name == "RICE":
        m = re.search(
            r"(?i)\bbrought\s+to\s+you\s+by\s+(?P<sponsor>[^\r\n.]+)",
            text,
        )
        if m:
            sponsors.extend(re.split(r"\s+(?:and|&)\s+", m.group("sponsor")))

        m = re.search(
            r"(?i)\bpowered\s+by\s+(?P<sponsor>.+?)(?=\s+through\b|\r?\n|$)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

        m = re.search(
            r"(?i)\bpresented\s+by\s+(?P<sponsor>.+?)(?=\s+is\s+|\]|\r?\n|$)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

        m = re.search(
            r"(?im)\bsupported\s+by\s+(?P<sponsor>[^\r\n]+)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

        m = re.search(
            r"(?i)\brice\s+is\s+partnering\s+with\s+"
            r"(?P<sponsor>.+?)(?=\s+to\s+|\r?\n|$)",
            text,
        )
        if m:
            sponsors.append(m.group("sponsor"))

        patterns = (
            r"(?im)this\s+video\s+is\s+brought\s+to\s+you\s+in\s+"
            r"collaboration\s+with\s+(?P<sponsor>[^\r\n]+)",
            r"(?im)this\s+video\s+will\s+be\s+produced\s+in\s+"
            r"collaboration\s+with\s+(?P<sponsor>[^\r\n]+)",
            r"(?im)brought\s+to\s+you\s+in\s+collaboration\s+with\s+"
            r"(?P<sponsor>[^\r\n]+)",
            r"(?im)^[^\S\r\n]*in\s+collaboration\s+with\s+"
            r"(?P<sponsor>[^\r\n]+)",
        )
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                sponsors.append(m.group("sponsor"))

    sponsors_list = unique_sponsors(sponsors)
    return (sponsors_list[0] if sponsors_list else None), ("telegram_explicit" if sponsors_list else "unresolved")


def clean_title_line(line: str) -> str:
    line = normalize_for_matching(line).strip()
    line = re.sub(r"^\[\s*ad\s*\]\s*", "", line, flags=re.IGNORECASE)
    line = re.sub(r"^[^\w]*📰\s*", "", line)
    line = re.sub(r"^\s*[➡👉]+\s*", "", line)
    return re.sub(r"\s+", " ", line).strip()


def derive_title(source_name: str, sponsored_text: str) -> str | None:
    lines = [
        clean_title_line(line)
        for line in sponsored_text.splitlines()
        if clean_title_line(line)
    ]
    if not lines:
        return None
    title = lines[0]
    if len(title) > 300:
        sentence = re.split(r"(?<=[.!?])\s+", title, maxsplit=1)[0]
        title = sentence if sentence else title[:300].rstrip()
    return title


def infer_content_type(row: dict[str, Any], sponsored_text: str) -> str:
    media_url = (clean_string(row.get("media_url")) or "").casefold()
    text_folded = sponsored_text.casefold()

    if re.search(r"\.(?:mp4|webm|mov)(?:\?|$)", media_url):
        return "video"
    if re.search(r"\.(?:jpg|jpeg|png|webp|gif)(?:\?|$)", media_url):
        return "image"
    if "podcast:" in text_folded or "#btpodcasts" in text_folded:
        return "audio"
    return "post"


def collect_media_urls(row: dict[str, Any]) -> list[str]:
    media = clean_string(row.get("media_url"))
    if media and media.startswith(("http://", "https://")):
        return [media]
    return []


def normalize_row(row: dict[str, Any], match_reason: str) -> dict[str, Any]:
    """Normalize a raw Telegram post into the sponsors BigQuery schema."""
    source_name = str(row.get("source_name") or "").strip()
    publisher = PUBLISHER_MAP.get(source_name, source_name)

    raw_text = normalize_for_matching(row.get("text")).strip()
    sponsored_text = extract_sponsored_segment(source_name, raw_text, match_reason)

    message_id = row.get("id")
    source_id = row.get("source_id") or row.get("sender")

    # Final content_url is strictly direct Telegram post URL
    content_url = telegram_post_url(source_name, message_id)

    sponsor, _method = explicit_sponsor_from_telegram(source_name, raw_text)
    sponsors_raw = [sponsor] if sponsor else []

    return {
        "record_id": stable_record_id(source_id, message_id),
        "source_platform": ["telegram"],
        "content_type": infer_content_type(row, sponsored_text),
        "publisher": publisher,
        "content_url": content_url,
        "title": derive_title(source_name, sponsored_text),
        "content_text": sponsored_text or None,
        "published_at": to_utc_iso(row.get("date")),
        "published_end": None,
        "sponsors_raw": sponsors_raw,
        "media_urls": collect_media_urls(row),
        "scraped_at": to_utc_iso(row.get("processed_at")),
    }


def validate_normalized_row(row: dict[str, Any]) -> None:
    if list(row.keys()) != OUTPUT_COLUMNS:
        raise ValueError(f"Output column schema mismatch: {list(row.keys())}")

    record_id = row["record_id"]
    if not isinstance(record_id, str) or not re.fullmatch(r"telegram_\d{16}", record_id):
        raise ValueError(f"Invalid Telegram record_id: {record_id!r}")

    if row["source_platform"] != ["telegram"]:
        raise ValueError(f"source_platform must equal ['telegram']: {row['source_platform']!r}")

    if not isinstance(row["sponsors_raw"], list):
        raise ValueError(f"sponsors_raw must be ARRAY<STRING>: {row['sponsors_raw']!r}")

    if not isinstance(row["media_urls"], list):
        raise ValueError(f"media_urls must be ARRAY<STRING>: {row['media_urls']!r}")

    content_url = row["content_url"]
    if not isinstance(content_url, str) or not content_url.startswith("https://t.me/"):
        raise ValueError(f"content_url must be direct t.me URL: {content_url!r}")
