"""
The Straits Times Website Scraper for BIM Self-Hosted Ingestion.
Scrapes branded content, partner specials and advertorials from straitstimes.com.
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

logger = logging.getLogger("bim.scraper.straits_times")

PUBLISHER = "The Straits Times"
START_URLS = [
    "https://www.straitstimes.com/tags/branded-content",
]


def is_article_url(url: str) -> bool:
    c = url.lower()
    return "/tags/" not in c and "/author/" not in c and "straitstimes.com/" in c and any(k in c for k in ["/singapore/", "/life/", "/business/", "/tech/", "/asia/", "/multimedia/"])


def scrape_article(url: str, client: Optional[httpx.Client] = None) -> Optional[Dict[str, Any]]:
    try:
        raw_html = fetch_html(url, client=client)
        soup = BeautifulSoup(raw_html, "html.parser")

        # Check if redirected to homepage or inaccessible
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else None
        if not title or title.lower() in ("the straits times", "straitstimes", "home"):
            logger.warning(f"Inaccessible or expired ST article page (no title/body): {url}")
            return None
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
            if p_text and len(p_text) > 20 and not p_text.startswith("Copyright"):
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = ["The Straits Times branded-content tag"]

        # Disclosures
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

        # Check for explicit partner labels or disclosures across tags
        for tag in soup.find_all(["p", "span", "div", "i"]):
            t = tag.get_text(strip=True)
            if len(t) < 120:
                m_part = re.search(r"(?:in partnership with|brought to you by|presented by|sponsored by)\s+([^.\n]+)", t, re.I)
                if m_part:
                    candidate_sp = m_part.group(1).strip().rstrip(".,;")
                    if candidate_sp and candidate_sp.lower() not in ("branded content", "the straits times"):
                        raw_sponsors.append(candidate_sp)
                        evidence.append(t)
                        break

        # Check standfirst and body for guest author affiliation / contributor organisation
        if not raw_sponsors:
            for p in body_parts[:4] + body_parts[-4:]:
                m_org = re.search(r"(?:argue|explains?|writes?)\s+([A-Z][A-Za-z0-9\s&]+?)\s+(?:president|director|founder|fellow|head|chair)", p)
                if not m_org:
                    m_org = re.search(r"This article was written by\s+[^,]+,\s+[^,]*?(?:at|for|of the|president of)\s+([A-Z][A-Za-z0-9\s&]+)", p)
                if m_org:
                    org_name = m_org.group(1).strip()
                    if org_name and org_name.lower() not in ("the straits times", "sph media"):
                        raw_sponsors.append(org_name)
                        evidence.append(f"Author affiliation: {org_name}")
                        break

        # Check closing call-to-action link destination domain
        if not raw_sponsors:
            for p in body_parts[-6:]:
                m_vis = re.search(r"visit\s*https?://(?:www\.)?([^/]+)", p, re.I)
                if m_vis and m_vis.group(1).lower() not in ("straitstimes.com", "sph.com.sg"):
                    domain = m_vis.group(1).split(".")[0]
                    brand = re.sub(r"(global|sg|singapore|online|official)$", "", domain, flags=re.I).capitalize()
                    if brand and brand.lower() not in ("straitstimes", "sph"):
                        raw_sponsors.append(brand)
                        evidence.append(p)
                        break

        # Check topic tags / badges if not yet extracted (excluding generic categories)
        GENERIC_TAGS = {
            "branded content", "branded", "asean", "sme/small and medium-sized enterprise",
            "ai/artificial intelligence", "singapore", "transport", "nutrition and diet",
            "food & beverage", "food and beverage", "food", "lifestyle", "arts", "culture",
            "business", "economy", "technology", "tech", "companies", "markets"
        }
        if not raw_sponsors:
            tags = [a.get_text(strip=True) for a in soup.select('a[href*="/tags/"]')]
            if any("branded" in t.lower() for t in tags):
                for tg in tags:
                    if tg.strip().lower() not in GENERIC_TAGS:
                        raw_sponsors.append(tg.strip())
                        evidence.append(f"Branded content tag: {tg.strip()}")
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
        logger.warning(f"Error scraping The Straits Times article {url}: {e}")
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
        page_url = f"https://www.straitstimes.com/tags/branded-content?page={page}"
        try:
            html_content = fetch_html(page_url, client=client)
            soup = BeautifulSoup(html_content, "html.parser")

            article_links = []
            heading_nodes = soup.select("main h2, main h3, main h4, main h5, h2, h3, h4, h5")
            candidate_elements = heading_nodes if heading_nodes else soup.find_all("a", href=True)
            for el in candidate_elements:
                a = el.find_parent("a") or (el if el.name == "a" else el.find("a"))
                if not a or not a.get("href"):
                    continue
                href = a["href"]
                full_url = urllib.parse.urljoin("https://www.straitstimes.com", href)
                c_url = canonicalize_url(full_url)
                if is_article_url(c_url) and c_url not in seen_urls:
                    seen_urls.add(c_url)
                    article_links.append(c_url)

            if not article_links:
                break

            logger.info(f"[The Straits Times] Found {len(article_links)} candidate articles on {page_url}")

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
            logger.error(f"[The Straits Times] Failed scraping listing {page_url}: {e}")
            break

    return results
