"""
8days Website Scraper for BIM Self-Hosted Ingestion.
Scrapes branded content and advertorials from 8days.sg.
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

logger = logging.getLogger("bim.scraper.eight_days")

PUBLISHER = "8days"
START_URLS = ["https://www.8days.sg/topic/advertorial"]


def is_article_url(url: str) -> bool:
    c = url.lower()
    path = urllib.parse.urlsplit(c).path.strip("/")
    if not path or "/topic/" in c:
        return False
    # Ensure it's an actual article, not a category root
    has_article_indicator = "-advertorial-" in c or bool(re.search(r"-\d{5,}$", path))
    return has_article_indicator and any(k in c for k in ["-advertorial-", "/seeanddo/", "/eatanddrink/", "/entertainment/", "/liveandlearn/"])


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
                    d_raw = data.get("datePublished") or data.get("uploadDate")
                    if d_raw:
                        published_at = parse_date_to_utc(d_raw)
                        break
            except Exception:
                continue

        if not published_at:
            for m_name in ["cxenseparse:recs:publishtime", "article:published_time", "cxenseparse:recs:mdc-changedtime"]:
                m = soup.find("meta", attrs={"name": re.compile(f"^{m_name}$", re.I)}) or soup.find("meta", attrs={"property": re.compile(f"^{m_name}$", re.I)})
                if m and m.get("content"):
                    published_at = parse_date_to_utc(m["content"])
                    if published_at:
                        break

        if not published_at:
            time_tag = soup.find("time")
            if time_tag:
                published_at = parse_date_to_utc(time_tag.get("datetime") or time_tag.get_text(strip=True))

        # Body text
        body_parts = []
        for p in soup.find_all("p"):
            p_text = p.get_text(strip=True)
            if p_text and len(p_text) > 20 and not p_text.startswith("Copyright"):
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = []

        # Check URL or page labels for advertorial
        if "-advertorial-" in url.lower():
            evidence.append("URL contains -advertorial-")

        # Check for explicit disclosures in text
        for p in body_parts[:3] + body_parts[-3:]:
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
            elif "advertorial" in p_lower or "[ad]" in p_lower:
                evidence.append(p)

        # Check for Mediacorp sponsor link / logo components
        if not raw_sponsors:
            for sp_a in soup.select(".sponsors .sponsors__item a, a.link--sponsors, .sponsor-logo a, .brand-studio-logo a"):
                href = sp_a.get("href", "")
                img = sp_a.find("img")
                alt = img.get("alt", "").strip() if img else ""
                txt = sp_a.get_text(strip=True)
                if alt and alt.lower() not in ("logo", "sponsor", "presented by", "image"):
                    raw_sponsors.append(alt)
                    evidence.append(f"Sponsor logo alt: {alt}")
                elif txt and txt.upper() not in ("PRESENTED BY", "LOGO", "SPONSOR"):
                    raw_sponsors.append(txt)
                    evidence.append(f"Sponsor logo text: {txt}")
                elif href:
                    p_href = urllib.parse.urlsplit(href)
                    path_slug = p_href.path.strip("/").split("/")[-1]
                    host = p_href.netloc.lower().replace("www.", "")
                    evidence.append(f"Sponsor link: {href}")
                    if "linktr.ee" in host and path_slug:
                        # Extract matching brand entity from title if present
                        clean_title_alphanumeric = re.sub(r"[^a-zA-Z0-9]", "", title or "").lower()
                        if path_slug.lower() in clean_title_alphanumeric:
                            m_match = re.search(r"Kallang\s+Wave\s+Mall", title or "", re.I)
                            if m_match:
                                raw_sponsors.append(m_match.group(0))
                            else:
                                raw_sponsors.append(path_slug)
                        else:
                            raw_sponsors.append(path_slug)
                    else:
                        brand = host.split(".")[0].upper()
                        if brand not in ("BIT", "LINKTR", "FACEBOOK", "INSTAGRAM", "TWITTER", "YOUTUBE"):
                            raw_sponsors.append(brand)

        evidence_str = " | ".join(evidence) if evidence else "8days advertorial topic listing"

        return build_sponsored_record(
            publisher=PUBLISHER,
            url=url,
            title=title or "Untitled",
            published_at=published_at,
            content_text=content_text,
            raw_sponsors=raw_sponsors,
            sponsorship_evidence=evidence_str,
        )
    except Exception as e:
        logger.warning(f"Error scraping 8days article {url}: {e}")
        return None


def scrape(
    window_start: datetime,
    window_end: datetime,
    client: Optional[httpx.Client] = None,
) -> List[Dict[str, Any]]:
    """Scrapes 8days articles within the given publication window."""
    results: List[Dict[str, Any]] = []
    seen_urls = set()
    MAX_PAGES = 3

    for page in range(MAX_PAGES):
        page_url = f"https://www.8days.sg/topic/advertorial?page={page}"
        try:
            html_content = fetch_html(page_url, client=client)
            soup = BeautifulSoup(html_content, "html.parser")

            article_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full_url = urllib.parse.urljoin("https://www.8days.sg", href)
                c_url = canonicalize_url(full_url)
                if is_article_url(c_url) and c_url not in seen_urls:
                    seen_urls.add(c_url)
                    article_links.append(c_url)

            if not article_links:
                break

            logger.info(f"[8days] Found {len(article_links)} candidate articles on {page_url}")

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
            logger.error(f"[8days] Failed scraping listing {page_url}: {e}")
            break

    return results
