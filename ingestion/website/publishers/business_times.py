"""
The Business Times Website Scraper for BIM Self-Hosted Ingestion.
Scrapes branded content and partner features from businesstimes.com.sg.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
import httpx

from ingestion.website.scraper import (
    fetch_html,
    canonicalize_url,
    parse_date_to_utc,
    is_in_reporting_window,
    build_sponsored_record,
)

logger = logging.getLogger("bim.scraper.business_times")

PUBLISHER = "The Business Times"
START_URLS = [
    "https://www.businesstimes.com.sg/keywords/branded-content",
]


def is_article_url(url: str) -> bool:
    c = url.lower()
    if not ("businesstimes.com.sg/" in c):
        return False
    path = urllib.parse.urlsplit(c).path.strip("/")
    if path.count("/") < 1 or "-" not in path or len(path) < 15:
        return False
    excluded = ("/keywords/", "/author/", "/subscribe", "/search", "/tag/", "/podcasts", "/video", "/events", "/category/")
    return not any(ex in c for ex in excluded)


def scrape_article(url: str, client: Optional[httpx.Client] = None) -> Optional[Dict[str, Any]]:
    try:
        raw_html = fetch_html(url, client=client)
        soup = BeautifulSoup(raw_html, "html.parser")

        # Title
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else None
        if not title:
            og_t = soup.find("meta", property="og:title")
            title = og_t["content"].strip() if og_t and og_t.get("content") else None

        # Published date
        published_at: Optional[datetime] = None
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict):
                    d = data.get("datePublished")
                    if d:
                        published_at = parse_date_to_utc(d)
                        break
            except Exception:
                continue

        if not published_at:
            m_time = soup.find("meta", property="article:published_time")
            if m_time and m_time.get("content"):
                published_at = parse_date_to_utc(m_time["content"])

        # Content text
        body_parts = []
        for p in soup.find_all("p"):
            p_text = p.get_text(strip=True)
            if p_text and len(p_text) > 20 and not p_text.startswith("Copyright"):
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = ["The Business Times branded-content tag"]

        # Check closing and opening paragraphs for commercial disclosures
        for p in body_parts[:3] + body_parts[-5:]:
            p_lower = p.lower()
            if "brought to you by" in p_lower:
                evidence.append(p)
                m = re.search(r"brought to you by\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())
            elif "in partnership with" in p_lower:
                evidence.append(p)
                m = re.search(r"in partnership with\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())

        # Check topic tags / badges for sponsor name when marked as Branded Content
        if not raw_sponsors:
            tag_nodes = soup.select("div.flex.flex-wrap a, .article-tags a, .tag-list a, .field--name-field-kicker a")
            tag_texts = [t.get_text(strip=True) for t in tag_nodes if t.get_text(strip=True)]
            if any("branded content" in t.lower() for t in tag_texts):
                for t in tag_texts:
                    t_clean = t.strip()
                    if t_clean.lower() not in ("branded content", "sponsored", "travel", "news", "companies & markets", "companies", "markets", "transport & logistics"):
                        raw_sponsors.append(t_clean)
                        evidence.append(f"Branded content topic badge: {t_clean}")
                        break

        return build_sponsored_record(
            publisher=PUBLISHER,
            url=url,
            title=title or "Untitled",
            published_at=published_at,
            content_text=content_text,
            raw_sponsors=raw_sponsors,
            sponsorship_evidence=" | ".join(evidence),
        )
    except Exception as e:
        logger.warning(f"Error scraping The Business Times article {url}: {e}")
        return None


def scrape(
    window_start: datetime,
    window_end: datetime,
    client: Optional[httpx.Client] = None,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_urls = set()
    MAX_PAGES = 3

    for page in range(MAX_PAGES):
        page_url = f"https://www.businesstimes.com.sg/keywords/branded-content?page={page}"
        try:
            html_content = fetch_html(page_url, client=client)
            soup = BeautifulSoup(html_content, "html.parser")

            article_links = []
            heading_nodes = soup.select("main h2 a, main h3 a, main h4 a, h2 a, h3 a, h4 a")
            candidate_tags = heading_nodes if heading_nodes else soup.find_all("a", href=True)
            for a in candidate_tags:
                href = a.get("href")
                if not href:
                    continue
                full_url = urllib.parse.urljoin("https://www.businesstimes.com.sg", href)
                c_url = canonicalize_url(full_url)
                if is_article_url(c_url) and c_url not in seen_urls:
                    seen_urls.add(c_url)
                    article_links.append(c_url)

            if not article_links:
                break

            logger.info(f"[The Business Times] Found {len(article_links)} candidate articles on {page_url}")

            page_dates = []
            for a_url in article_links:
                record = scrape_article(a_url, client=client)
                if record and record.get("published_at"):
                    pub_dt = parse_date_to_utc(record["published_at"])
                    page_dates.append(pub_dt)
                    if is_in_reporting_window(pub_dt, window_start, window_end):
                        results.append(record)

            if page_dates and all(d < window_start for d in page_dates if d):
                break
        except Exception as e:
            logger.error(f"[The Business Times] Failed scraping listing {page_url}: {e}")
            break

    return results
