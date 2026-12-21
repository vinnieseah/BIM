"""
CNA Brand Studio Website Scraper for BIM Self-Hosted Ingestion.
Scrapes commercial partner features from CNA Brand Studio (channelnewsasia.com).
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

logger = logging.getLogger("bim.scraper.cna")

PUBLISHER = "CNA"
START_URLS = [
    "https://www.channelnewsasia.com/brandstudio?page=0&sort_by=field_release_date_value&sort_order=DESC",
    "https://www.channelnewsasia.com/brandstudio",
]


def is_brand_studio_url(url: str) -> bool:
    c = url.lower()
    return bool(re.search(r"/(?:brand-studio|brandstudio)/[^/?#]+", c))


def scrape_article(url: str, client: Optional[httpx.Client] = None) -> Optional[Dict[str, Any]]:
    try:
        raw_html = fetch_html(url, client=client)
        soup = BeautifulSoup(raw_html, "html.parser")

        # Title
        title = None
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict):
                    t = data.get("headline") or data.get("name")
                    if t:
                        title = t.strip()
                        break
            except Exception:
                continue

        if not title:
            h1 = soup.find("h1")
            title = h1.get_text(strip=True) if h1 else None
        if not title:
            og_t = soup.find("meta", property="og:title")
            title = og_t["content"].strip() if og_t and og_t.get("content") else None

        if title:
            title = re.sub(r"\s*[|\-]\s*CNA(?:\s+Luxury|\s+Lifestyle)?\s*$", "", title, flags=re.I).strip()

        # Published Date
        published_at: Optional[datetime] = None
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict):
                    d = data.get("datePublished") or data.get("dateCreated")
                    if d:
                        published_at = parse_date_to_utc(d)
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

        # Content text
        body_parts = []
        for p in soup.find_all(["p", "h2", "h3", "h4"]):
            p_text = p.get_text(strip=True)
            if p_text and len(p_text) > 15:
                body_parts.append(p_text)
        content_text = "\n\n".join(body_parts)
        if not content_text and title:
            # Fallback to meta description or og:description if body is dynamically loaded
            meta_desc = soup.find("meta", property="og:description") or soup.find("meta", attrs={"name": "description"})
            if meta_desc and meta_desc.get("content"):
                content_text = meta_desc["content"].strip()
            else:
                content_text = f"[Brand Studio feature: {title}]"

        # Sponsor & Evidence extraction
        raw_sponsors = []
        evidence = ["CNA Brand Studio feature"]

        # Check for brand studio logo component or sponsor element
        for sp_a in soup.select(".sponsors .sponsors__item a, a.link--sponsors, .brand-studio-logo a, .logo-with-text a"):
            href = sp_a.get("href", "")
            img = sp_a.find("img")
            alt = img.get("alt", "").strip() if img else ""
            txt = sp_a.get_text(strip=True)
            if alt and alt.lower() not in ("logo", "sponsor", "image", "photo", "banner", "presented by"):
                raw_sponsors.append(alt)
                evidence.append(f"Sponsor logo alt: {alt}")
            elif txt and txt.upper() not in ("PRESENTED BY", "LOGO", "SPONSOR"):
                raw_sponsors.append(txt)
                evidence.append(f"Sponsor logo text: {txt}")
            elif href:
                p_href = urllib.parse.urlsplit(href)
                host = p_href.netloc.lower().replace("www.", "")
                parts = host.split(".")
                brand = parts[0].upper() if parts else host
                if brand and brand not in ("BIT", "LINKTR", "FACEBOOK", "INSTAGRAM", "TWITTER", "YOUTUBE"):
                    raw_sponsors.append(brand)
                    evidence.append(f"Sponsor link domain: {href} ({brand})")

        # Check image assets or meta for sponsor indications (e.g. Marina Bay Sands mbs- hero images)
        for img in soup.find_all("img", src=True):
            src = img["src"].lower()
            if "mbs-" in src or "marinabaysands" in src:
                raw_sponsors.append("Marina Bay Sands")
                evidence.append(f"Image asset sponsor indicator: {src.split('/')[-1]}")
                break
        if not raw_sponsors:
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                img_c = og_img["content"].lower()
                if "mbs-" in img_c or "marinabaysands" in img_c:
                    raw_sponsors.append("Marina Bay Sands")
                    evidence.append("og:image asset: mbs-festive-hero-image")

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
        logger.warning(f"Error scraping CNA article {url}: {e}")
        return None


def scrape(
    window_start: datetime,
    window_end: datetime,
    client: Optional[httpx.Client] = None,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_urls = set()
    MAX_PAGES = 3

    for base_url in [
        "https://www.channelnewsasia.com/brandstudio?sort_by=field_release_date_value&sort_order=DESC",
        "https://www.channelnewsasia.com/brandstudio",
    ]:
        for page in range(MAX_PAGES):
            page_url = f"{base_url}&page={page}" if "?" in base_url else f"{base_url}?page={page}"
            try:
                html_content = fetch_html(page_url, client=client)
                soup = BeautifulSoup(html_content, "html.parser")

                article_links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full_url = urllib.parse.urljoin("https://www.channelnewsasia.com", href)
                    c_url = canonicalize_url(full_url)
                    if is_brand_studio_url(c_url) and c_url not in seen_urls:
                        seen_urls.add(c_url)
                        article_links.append(c_url)

                if not article_links:
                    break

                logger.info(f"[CNA] Found {len(article_links)} Brand Studio articles on {page_url}")

                page_dates = []
                for a_url in article_links:
                    record = scrape_article(a_url, client=client)
                    if record and record.get("published_at"):
                        pub_dt = parse_date_to_utc(record["published_at"])
                        page_dates.append(pub_dt)
                        if is_in_reporting_window(pub_dt, window_start, window_end):
                            results.append(record)

                # Stop pagination if all articles on the page are older than window_start
                if page_dates and all(d < window_start for d in page_dates if d):
                    break

            except Exception as e:
                logger.error(f"[CNA] Failed scraping listing {page_url}: {e}")
                break

    return results
