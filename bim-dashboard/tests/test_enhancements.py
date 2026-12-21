"""Unit tests for BIM Dashboard Enhancements:
- Global Canonical Brand Search API
- Telegram Engagement Enrichment
- DOM element existence in index.html & content.html
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as dashboard_app
import bigquery_client

client = TestClient(dashboard_app.app)


def test_brand_search_endpoint_returns_results():
    """Verify that /api/dashboard/brand-search responds with 200 and matches expected structure."""
    resp = client.get("/api/dashboard/brand-search?q=")
    assert resp.status_code == 200
    # Empty query returns top sponsors default list
    assert isinstance(resp.json(), list)

    resp_grab = client.get("/api/dashboard/brand-search?q=Grab")
    assert resp_grab.status_code == 200
    data = resp_grab.json()
    assert isinstance(data, list)
    if data:
        assert "sponsor_id" in data[0]
        assert "true_name" in data[0]


def test_brand_search_matching_logic():
    """Mock dictionary entries and verify canonical matching, alias matching, and sponsor_id matching."""
    mock_dict = [
        {
            "sponsor_id": "SP0010",
            "true_name": "Grab",
            "aliases": ["Grab Holdings", "GrabFood", "GrabPay"],
            "aliases_str": "Grab Holdings | GrabFood | GrabPay",
            "primary_industry": "Transportation / Food Delivery",
            "sub_industry": "",
            "entity_type": "ORGANISATION",
            "is_event": False,
            "parent_ids": [],
            "parent_names": [],
            "combined_name_pool": ["grab", "grab holdings", "grabfood", "grabpay"],
            "legal_name": "Grab Holdings Inc",
            "subsumed_under_id": None,
            "verification_status": "VERIFIED",
            "supporting_evidence": "",
        },
        {
            "sponsor_id": "SP0100",
            "true_name": "Shopee",
            "aliases": ["Shopee Singapore", "ShopeePay"],
            "aliases_str": "Shopee Singapore | ShopeePay",
            "primary_industry": "E-Commerce",
            "sub_industry": "",
            "entity_type": "ORGANISATION",
            "is_event": False,
            "parent_ids": ["SP0050"],
            "parent_names": ["Sea Group"],
            "combined_name_pool": ["shopee", "shopee singapore", "shopeepay"],
            "legal_name": "Shopee Singapore Pte Ltd",
            "subsumed_under_id": None,
            "verification_status": "VERIFIED",
            "supporting_evidence": "",
        },
    ]

    with patch.object(dashboard_app.bq_service, "get_dictionary_entries", return_value=mock_dict):
        # Match by canonical true name
        resp = client.get("/api/dashboard/brand-search?q=Grab")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) >= 1
        assert data[0]["sponsor_id"] == "SP0010"
        assert data[0]["true_name"] == "Grab"

        # Match by alias
        resp_alias = client.get("/api/dashboard/brand-search?q=GrabFood")
        assert resp_alias.status_code == 200
        data_alias = resp_alias.json()
        assert len(data_alias) >= 1
        assert data_alias[0]["sponsor_id"] == "SP0010"

        # Match by sponsor_id
        resp_id = client.get("/api/dashboard/brand-search?q=SP0100")
        assert resp_id.status_code == 200
        data_id = resp_id.json()
        assert len(data_id) >= 1
        assert data_id[0]["true_name"] == "Shopee"


def test_enrich_telegram_engagement_logic():
    """Test that _enrich_telegram_engagement parses raw_ingestion.telegram_posts correctly."""
    service = bigquery_client.BigQueryDataService()

    # Empty rows input
    assert service._enrich_telegram_engagement([]) == []

    # Non-telegram rows
    non_tg_rows = [{"source_platform": ["AsiaOne"], "content_url": "https://asiaone.com/article"}]
    assert service._enrich_telegram_engagement(non_tg_rows) == non_tg_rows

    # Mock BigQuery US query result
    fake_tg_row = MagicMock()
    fake_tg_row.post_url = "https://t.me/goodlobang/1234"
    fake_tg_row.views = 50000
    fake_tg_row.reactions_count = 120
    fake_tg_row.raw_data = '{"reactions": [{"emoji": "👍", "count": 100}, {"emoji": "❤️", "count": 20}]}'
    fake_tg_row.loaded_at = MagicMock()
    fake_tg_row.loaded_at.isoformat.return_value = "2026-11-18T10:00:00Z"

    mock_client_us = MagicMock()
    mock_client_us.query.return_value.result.return_value = [fake_tg_row]

    with patch.object(service, "client_us", mock_client_us):
        input_rows = [
            {"source_platform": ["Telegram"], "content_url": "https://t.me/goodlobang/1234"},
            {"source_platform": ["AsiaOne"], "content_url": "https://asiaone.com/article2"},
        ]
        enriched = service._enrich_telegram_engagement(input_rows)
        assert len(enriched) == 2

        # First item should be enriched
        tg_item = enriched[0]
        assert "telegram_engagement" in tg_item
        eng = tg_item["telegram_engagement"]
        assert eng["views"] == 50000
        assert eng["reactions_count"] == 120
        assert eng["loaded_at"] == "2026-11-18T10:00:00Z"

        # Second item should have None for telegram_engagement
        non_tg_item = enriched[1]
        assert non_tg_item.get("telegram_engagement") is None


def test_frontend_enhancement_elements_exist():
    """Verify that all required DOM containers and elements exist in frontend files."""
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    content_html = (ROOT / "static" / "content.html").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    content_js = (ROOT / "static" / "content.js").read_text(encoding="utf-8")
    style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")

    # Global brand search in index.html
    assert 'id="global-brand-search"' in index_html
    assert 'id="brand-search-autocomplete"' in index_html
    assert 'id="btn-clear-brand-search"' in index_html

    # Conditional brand intelligence dashboard in index.html
    assert 'id="brand-intelligence-section"' in index_html
    assert 'id="brand-intelligence-container"' in index_html

    # Content Explorer engagement column header in content.html
    assert "Engagement" in content_html

    # JS functionality
    assert "initBrandSearchListeners" in app_js
    assert "renderBrandIntelligenceDashboard" in app_js
    assert "telegram_engagement" in content_js

    # CSS styles
    assert ".brand-intelligence-section" in style_css
    assert ".brand-search-input-wrapper" in style_css
    assert "--primary-orange: #FF6600" in style_css
    assert "--header-black: #16181B" in style_css


def test_monochrome_color_refinements():
    """Verify monochrome color refinement tokens and heatmap styles."""
    style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    # Monochrome design tokens
    assert "--chart-primary: #414141" in style_css
    assert "--chart-secondary: #929292" in style_css
    assert "--chart-tertiary: #D4D4D4" in style_css
    assert "--selected-bg: #FFF0E9" in style_css

    # Grayscale heatmap gradient & AsiaOne highlights
    assert "linear-gradient(to right, #F5F5F5, #262626)" in style_css
    assert ".heatmap-asiaone-header" in style_css
    assert ".heatmap-asiaone-col" in style_css
    assert ".heatmap-asiaone-row" in style_css

    # Weekly trend chart charcoal styling
    assert "#414141" in app_js
    assert "rgba(38, 38, 38," in app_js


def test_brand_search_with_parent_child_metadata():
    """Verify search returns canonical entity badges and children relationships."""
    resp = client.get("/api/dashboard/brand-search?q=OCBC")
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) > 0
    ocbc_item = next((r for r in results if r.get("sponsor_id") == "SP0021"), None)
    assert ocbc_item is not None
    assert ocbc_item["canonical_name"] == "OCBC"
    assert ocbc_item["is_parent"] is True
    assert ocbc_item["children_count"] >= 4


def test_company_spotlight_brand_intelligence_ocbc():
    """Verify Brand Intelligence returns complete sales intelligence for OCBC SP0021."""
    resp = client.post("/api/dashboard/company-spotlight", json={"company_name": "OCBC", "sponsor_id": "SP0021"})
    assert resp.status_code == 200
    data = resp.json()

    assert data.get("canonical_name") == "OCBC"
    assert data.get("sponsor_id") == "SP0021"

    hier = data.get("hierarchy", {})
    assert hier.get("is_parent") is True
    assert hier.get("children_count") >= 4
    child_names = [c.get("name") for c in hier.get("dictionary_children", [])]
    assert "FRANK by OCBC" in child_names
    assert "Bank of Singapore" in child_names

    cov = data.get("coverage", {})
    assert cov.get("total_content") >= 11
    assert cov.get("asiaone_content") == 0
    assert cov.get("other_content") >= 11
    assert cov.get("asiaone_share_pct") == 0.0
    assert "Active elsewhere, with no observed AsiaOne content" in cov.get("status_text", "")

    pubs = data.get("publishers_used_list", [])
    ao_entry = next((p for p in pubs if p.get("publisher") == "AsiaOne"), None)
    assert ao_entry is not None
    assert ao_entry["count"] == 0
    assert ao_entry["is_pinned"] is True

    recent = data.get("recent_content", [])
    assert len(recent) >= 11


def test_telegram_engagement_endpoints():
    """Verify market-wide and brand-specific Telegram analytics with accurate null handling."""
    # Market-wide
    resp_market = client.post("/api/dashboard/telegram-engagement", json={})
    assert resp_market.status_code == 200
    m_data = resp_market.json()
    assert "total_posts" in m_data
    assert "total_views" in m_data
    assert "total_reactions" in m_data

    # Brand-specific (OCBC)
    resp_ocbc = client.post("/api/dashboard/telegram-engagement", json={"sponsor_id": "SP0021"})
    assert resp_ocbc.status_code == 200
    o_data = resp_ocbc.json()
    assert o_data.get("total_posts") >= 3
    # When metrics are observed, they must be numeric; unobserved metrics must be None (not fabricated)
    if o_data.get("total_views") is not None:
        assert isinstance(o_data.get("total_views"), int)

    # Brand with no telegram posts (unobserved metrics must be None, not fabricated or estimated)
    resp_none = client.post("/api/dashboard/telegram-engagement", json={"sponsor_id": "SP999999"})
    assert resp_none.status_code == 200
    n_data = resp_none.json()
    assert n_data.get("total_posts") == 0
    assert n_data.get("total_views") is None
    assert n_data.get("total_reactions") is None


def test_dictionary_redirect_to_review_tab():
    """Verify /dictionary performs a 302 redirect to /review?tab=dictionary."""
    resp = client.get("/dictionary", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers.get("location") == "/review?tab=dictionary"


def test_advertiser_opportunities_and_recent_content_endpoint():
    """Verify /api/dashboard/competitors returns advertiser_opportunities and recent_sponsored_content."""
    resp = client.post("/api/dashboard/competitors", json={})
    assert resp.status_code == 200
    data = resp.json()

    assert "top_companies" in data
    assert "longest_campaigns" in data
    assert "advertiser_opportunities" in data
    assert "recent_sponsored_content" in data

    opps = data["advertiser_opportunities"]
    assert isinstance(opps, list)
    if len(opps) > 0:
        first_opp = opps[0]
        assert "company" in first_opp
        assert "other_media_count" in first_opp
        assert first_opp.get("asiaone_count", 0) == 0
        assert "publishers_str" in first_opp

    recent = data["recent_sponsored_content"]
    assert isinstance(recent, list)
    if len(recent) > 0:
        first_rec = recent[0]
        assert "title" in first_rec
        assert "publisher" in first_rec


def test_navigation_simplified_across_pages():
    """Verify top navigation on all pages strictly shows 3 main items without loose Core Dictionary."""
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    review_html = (ROOT / "static" / "review.html").read_text(encoding="utf-8")
    pm_html = (ROOT / "static" / "pipeline_monitor.html").read_text(encoding="utf-8")
    content_html = (ROOT / "static" / "content.html").read_text(encoding="utf-8")

    for html_txt, name in [
        (index_html, "index.html"),
        (review_html, "review.html"),
        (pm_html, "pipeline_monitor.html"),
        (content_html, "content.html"),
    ]:
        # Top nav should not have a top-level link to /dictionary
        nav_part = html_txt.split("<nav class=\"header-nav\">")[1].split("</nav>")[0]
        assert '<a href="/dictionary" class="nav-link' not in nav_part, f"{name} contains top-level dictionary link"
        assert '<a href="/"' in nav_part
        assert '<a href="/review"' in nav_part
        assert '<a href="/pipeline-monitor"' in nav_part

    # review.html must have the 2 tab buttons and embedded core dictionary panel
    assert 'id="tab-btn-review"' in review_html
    assert 'id="tab-btn-dictionary"' in review_html
    assert 'id="panel-human-review"' in review_html
    assert 'id="panel-core-dictionary"' in review_html


