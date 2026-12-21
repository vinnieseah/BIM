"""
Vulcan Post Website Scraper for BIM Self-Hosted Ingestion.
Scrapes sponsored articles from vulcanpost.com.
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

logger = logging.getLogger("bim.scraper.vulcan_post")

PUBLISHER = "Vulcan Post"
START_URLS = [
    "https://vulcanpost.com/category/sponsored/",
]


def is_article_url(url: str) -> bool:
    c = url.lower()
    return "/category/" not in c and "/author/" not in c and "vulcanpost.com/" in c and bool(re.search(r"vulcanpost\.com/\d+/", c))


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

        # Body text
        body_parts = []
        for p in soup.find_all("p"):
            p_text = p.get_text(strip=True)
            if p_text and len(p_text) > 20:
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = ["Vulcan Post sponsored category"]

        for p in body_parts:
            p_lower = p.lower()
            m_collab = re.search(
                r"\[\s*this\s+is\s+a\s+(?:sponsored|spnosored)\s+article\s+(?:written\s+in\s+collaboration\s+with|with|in\s+partnership\s+with|brought\s+to\s+you\s+by)\s*([^\]]+)\]",
                p,
                re.I,
            )
            if m_collab:
                evidence.append(p)
                raw_sponsors.append(m_collab.group(1).strip().rstrip(".,;"))
            elif "brought to you by" in p_lower:
                evidence.append(p)
                m = re.search(r"brought to you by\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())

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
        logger.warning(f"Error scraping Vulcan Post article {url}: {e}")
        return None


def scrape(
    window_start: datetime,
    window_end: datetime,
    client: Optional[httpx.Client] = None,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_urls = set()
    MAX_PAGES = 3

    for page in range(1, MAX_PAGES + 1):
        page_url = f"https://vulcanpost.com/category/sponsored/page/{page}/" if page > 1 else "https://vulcanpost.com/category/sponsored/"
        try:
            html_content = fetch_html(page_url, client=client)
            soup = BeautifulSoup(html_content, "html.parser")

            article_links = []
            title_nodes = soup.select(".article-title a")
            candidate_tags = title_nodes if title_nodes else soup.select("h2 a, h3 a")
            for a in candidate_tags:
                href = a.get("href")
                if not href:
                    continue
                full_url = urllib.parse.urljoin("https://vulcanpost.com", href)
                c_url = canonicalize_url(full_url)
                if is_article_url(c_url) and c_url not in seen_urls:
                    seen_urls.add(c_url)
                    article_links.append(c_url)

            if not article_links:
                break

            logger.info(f"[Vulcan Post] Found {len(article_links)} candidate articles on {page_url}")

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
            logger.error(f"[Vulcan Post] Failed scraping listing {page_url}: {e}")
            break

    return results
