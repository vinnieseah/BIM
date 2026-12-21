"""
Mothership Website Scraper for BIM Self-Hosted Ingestion.
Scrapes branded content and sponsored stories from mothership.sg.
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

logger = logging.getLogger("bim.scraper.mothership")

PUBLISHER = "Mothership"
START_URLS = [
    "https://mothership.sg/category/branded/",
    "https://mothership.sg/category/sponsored-content/",
]


def is_article_url(url: str) -> bool:
    c = url.lower()
    return "/category/" not in c and "/author/" not in c and "/tag/" not in c and bool(re.search(r"mothership\.sg/\d{4}/\d{2}/[^/]+", c))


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

        if not published_at:
            time_node = soup.select_one(".time") or soup.select_one(".author-time") or soup.select_one(".meta-time")
            if time_node:
                t_str = time_node.get_text(strip=True)
                # Filter out author name if present: e.g. "BrandedTan Min-WeiDecember 14, 2026, 11:30 AM"
                m_date = re.search(r"([A-Za-z]+\s+\d{1,2},\s+\d{4},\s+\d{1,2}:\d{2}\s+[AP]M)", t_str, re.I)
                if m_date:
                    published_at = parse_date_to_utc(m_date.group(1))
                else:
                    published_at = parse_date_to_utc(t_str)

        # Content text
        body_parts = []
        for p in soup.find_all("p"):
            p_text = p.get_text(strip=True)
            if p_text and len(p_text) > 20 and not p_text.startswith("Top image"):
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = ["Mothership branded category article"]

        # Check closing and opening paragraphs for commercial disclosures
        pat_branded_closing = re.compile(
            r"(?:Thanks to this|This)\s+(?:branded|sponsored)\s+(?:article|post|content)\s+"
            r"(?:by|in collaboration with|developed with|developed in collaboration with|brought to you by|produced in collaboration with)\s+"
            r"(.+?)(?:\s+(?:made|cleared|helped|reminded|got|allows|led|convinced|makes)|,\s*(?:the|this)\s+writer|(?:\.(?:\s+|$))|\n|$)",
            re.I,
        )

        for p in body_parts[:3] + body_parts[-5:]:
            p_lower = p.lower()
            m_brand = pat_branded_closing.search(p)
            if m_brand:
                evidence.append(p)
                raw_extracted = m_brand.group(1).strip().rstrip(".,;")
                # Handle co-sponsors e.g. "gov.sg and MFA"
                if " and " in raw_extracted:
                    for sub in raw_extracted.split(" and "):
                        if sub.strip():
                            raw_sponsors.append(sub.strip())
                else:
                    raw_sponsors.append(raw_extracted)
            elif "in partnership with" in p_lower:
                evidence.append(p)
                m = re.search(r"in partnership with\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())
            elif "brought to you by" in p_lower:
                evidence.append(p)
                m = re.search(r"brought to you by\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())
            elif "sponsored by" in p_lower:
                evidence.append(p)
                m = re.search(r"sponsored by\s+([^.\n]+)", p, re.I)
                if m:
                    raw_sponsors.append(m.group(1).strip())
            elif "this article is an advertisement" in p_lower or "advertorial" in p_lower:
                evidence.append(p)

        return build_sponsored_record(
            publisher=PUBLISHER,
            url=url,
            title=title or "Untitled",
            published_at=published_at,
            content_text=content_text,
            raw_sponsors=list(dict.fromkeys(raw_sponsors)),
            sponsorship_evidence=" | ".join(evidence),
        )
    except Exception as e:
        logger.warning(f"Error scraping Mothership article {url}: {e}")
        return None


def scrape(
    window_start: datetime,
    window_end: datetime,
    client: Optional[httpx.Client] = None,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_urls = set()

    for start_url in START_URLS:
        try:
            html_content = fetch_html(start_url, client=client)
            soup = BeautifulSoup(html_content, "html.parser")

            article_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full_url = urllib.parse.urljoin("https://mothership.sg", href)
                c_url = canonicalize_url(full_url)
                if is_article_url(c_url) and c_url not in seen_urls:
                    seen_urls.add(c_url)
                    article_links.append(c_url)

            logger.info(f"[Mothership] Found {len(article_links)} candidate articles on {start_url}")

            for a_url in article_links:
                record = scrape_article(a_url, client=client)
                if record and record["published_at"]:
                    pub_dt = parse_date_to_utc(record["published_at"])
                    if is_in_reporting_window(pub_dt, window_start, window_end):
                        results.append(record)
        except Exception as e:
            logger.error(f"[Mothership] Failed scraping listing {start_url}: {e}")

    return results
