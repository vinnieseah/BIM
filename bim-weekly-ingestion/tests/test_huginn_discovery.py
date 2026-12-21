"""Tests for Huginn BigQuery supplementary sponsored-content discovery."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

INGESTION_ROOT = Path(__file__).resolve().parents[1]
if str(INGESTION_ROOT) not in sys.path:
    sys.path.insert(0, str(INGESTION_ROOT))

import huginn_discovery as hd  # noqa: E402
from website_pipeline import stable_website_record_id  # noqa: E402


WIN_START = datetime(2026, 11, 8, 16, 0, 0, tzinfo=timezone.utc)  # 2026-11-09 00:00 SGT
WIN_END = datetime(2026, 11, 15, 16, 0, 0, tzinfo=timezone.utc)   # 2026-11-16 00:00 SGT


def test_url_canonicalization_and_publisher_mapping():
    assert hd.map_huginn_publisher("straitstimes") == "The Straits Times"
    assert hd.map_huginn_publisher("mustsharenews") == "MustShareNews"
    assert hd.map_huginn_publisher("zaobao") is None

    u1 = "https://www.straitstimes.com/singapore/story-slug?utm_source=fb&fbclid=123#section"
    u2 = "http://m.straitstimes.com/singapore/story-slug/amp/"
    assert hd.canonicalize_huginn_url(u1) == "https://straitstimes.com/singapore/story-slug"
    assert hd.canonicalize_huginn_url(u1) == hd.canonicalize_huginn_url(u2)

    # Article-identifying query parameters must be preserved
    id_url_a = "https://www.asiaone.com/article?id=1001&utm_medium=social"
    id_url_b = "https://www.asiaone.com/article?id=1002&utm_medium=social"
    assert hd.canonicalize_huginn_url(id_url_a) != hd.canonicalize_huginn_url(id_url_b)
    assert hd.url_path_key(id_url_a) == hd.url_path_key(id_url_b)


def test_huginn_discovery_dedup_screening_tiers_and_guards():
    existing_url = "https://www.straitstimes.com/life/existing-story"
    deleted_url = "https://mothership.sg/2026/11/deleted-story/"
    uncertain_dup_url = "https://www.asiaone.com/article?id=200"

    existing_map = {
        stable_website_record_id("The Straits Times", existing_url, "2026-11-10T04:00:00Z"): {
            "record_id": stable_website_record_id("The Straits Times", existing_url, "2026-11-10T04:00:00Z"),
            "publisher": "The Straits Times",
            "content_url": existing_url,
            "title": "Existing Branded Story",
            "published_at": "2026-11-10T04:00:00Z",
        },
        stable_website_record_id("AsiaOne", uncertain_dup_url, "2026-11-10T04:00:00Z"): {
            "record_id": stable_website_record_id("AsiaOne", uncertain_dup_url, "2026-11-10T04:00:00Z"),
            "publisher": "AsiaOne",
            "content_url": uncertain_dup_url,
            "title": "Other Query Article",
            "published_at": "2026-11-10T04:00:00Z",
        },
    }
    deleted_id = stable_website_record_id("Mothership", deleted_url, "2026-11-10T05:00:00Z")

    mock_rows = [
        # 1. Exact/tracking/AMP/mobile duplicate -> already_in_bim
        {
            "url": "http://m.straitstimes.com/life/existing-story/amp?utm_source=tg&fbclid=abc",
            "publisher": "straitstimes",
            "headline": "Existing Branded Story",
            "published_at": "2026-11-10T04:00:00Z",
            "body_text": "Branded Content\nThis article was produced in partnership with Acme.",
            "text_signal": True,
        },
        # 2. Deleted/rejected -> never reintroduced
        {
            "url": "https://mothership.sg/2026/11/deleted-story/?utm_campaign=x",
            "publisher": "mothership",
            "headline": "Deleted Story",
            "published_at": "2026-11-10T05:00:00Z",
            "body_text": "This branded article by FooCorp was rejected.",
            "text_signal": True,
        },
        # 3. Uncertain duplicate (same path, differing non-tracking query param)
        {
            "url": "https://www.asiaone.com/article?id=201",
            "publisher": "asiaone",
            "headline": "Different Query Param Variant",
            "published_at": "2026-11-11T02:00:00Z",
            "body_text": "This article is brought to you by BarBank.",
            "text_signal": True,
        },
        # 4. Missed genuine sponsored article (Tier 1) + late-arriving previous week
        {
            "url": "https://www.straitstimes.com/business/missed-sginnovate?utm_source=fb",
            "publisher": "straitstimes",
            "headline": "Deep-tech hiring programme",
            "byline": "The Straits Times",
            "published_at": "2026-11-02T20:00:00Z",  # prior overlapping week
            "body_text": "Branded Content\nFull body here.\nThis article was produced in partnership with SGInnovate.\nSee more on\nBranded content",
            "text_signal": True,
        },
        # 5. Mothership closing disclosure without header
        {
            "url": "https://mothership.sg/2026/11/ica-work-study/",
            "publisher": "mothership",
            "headline": "Why join ICA",
            "published_at": "2026-11-12T06:00:00Z",
            "body_text": "Story text...\nThis Immigration & Checkpoints Authority-branded article made the writer reflect.",
            "text_signal": True,
        },
        # 6. Explicit disclosure without identifiable sponsor -> ingested with empty sponsors_raw
        {
            "url": "https://www.straitstimes.com/singapore/survey-methodology-2027",
            "publisher": "straitstimes",
            "headline": "Survey Methodology 2027",
            "published_at": "2026-11-11T04:00:00Z",
            "body_text": "SPONSORED CONTENT\nDetailed survey methodology text.",
            "text_signal": True,
        },
        # 7. Multi-sponsor disclosure separated by ';'
        {
            "url": "https://mustsharenews.com/joint-collab/",
            "publisher": "mustsharenews",
            "headline": "Joint Event",
            "published_at": "2026-11-12T04:00:00Z",
            "body_text": "Joint Event\nBranded\nEvent copy.\nThis post was brought to you in collaboration with Brand Alpha; Brand Beta.",
            "text_signal": True,
        },
        # 8. Normal news prose mentioning partnership -> rejected cleanly
        {
            "url": "https://www.straitstimes.com/singapore/polytechnic-rally",
            "publisher": "straitstimes",
            "headline": "Istana open house",
            "published_at": "2026-11-11T09:00:00Z",
            "body_text": "The stamp rally was developed in partnership with Singapore Polytechnic.",
            "text_signal": True,
        },
        # 9. Product/how-to guide without disclosure -> rejected cleanly
        {
            "url": "https://www.channelnewsasia.com/singapore/air-purifier-guide-1234",
            "publisher": "cna",
            "headline": "How to maintain your air purifier",
            "published_at": "2026-11-11T08:00:00Z",
            "body_text": "Experts share tips on HEPA filters.",
            "text_signal": False,
        },
        # 10. Pre-2026 article with disclosure -> rejected by retention cutoff
        {
            "url": "https://www.straitstimes.com/old-branded-article",
            "publisher": "straitstimes",
            "headline": "Old 2025 Branded Article",
            "published_at": "2025-12-31T10:00:00Z",
            "body_text": "Branded Content\nThis article was produced in partnership with OldCo.",
            "text_signal": True,
        },
        # 11. Invalid/missing published_at -> skipped
        {
            "url": "https://www.straitstimes.com/missing-date-branded",
            "publisher": "straitstimes",
            "headline": "Missing Date",
            "published_at": None,
            "body_text": "Branded Content\nSome text.",
            "text_signal": True,
        },
        # 12. Tier 2 redirect already in BIM -> skipped
        {
            "url": "https://www.straitstimes.com/special/redirect-slug",
            "publisher": "straitstimes",
            "headline": "Redirected Slug",
            "published_at": "2026-11-13T04:00:00Z",
            "body_text": "Brought to you in partnership with RedirectCo.",
            "text_signal": True,
        },
        # 13. Borderline escalated to Tier 3 -> CONFIRMED_SPONSORED vs UNCERTAIN
        {
            "url": "https://www.businesstimes.com.sg/companies/bt-partner-feature",
            "publisher": "businesstimes",
            "headline": "Partner feature",
            "published_at": "2026-11-13T04:00:00Z",
            "body_text": "Read this paid partnership summary from PartnerBank.",
            "text_signal": True,
        },
        {
            "url": "https://www.businesstimes.com.sg/companies/uncertain-feature",
            "publisher": "businesstimes",
            "headline": "Uncertain article",
            "published_at": "2026-11-13T05:00:00Z",
            "body_text": "Read this unclear paid post mention.",
            "text_signal": True,
        },
        # 14. Unmonitored publisher -> skipped
        {
            "url": "https://www.zaobao.com.sg/news/abc",
            "publisher": "zaobao",
            "headline": "Zaobao Branded",
            "published_at": "2026-11-12T04:00:00Z",
            "body_text": "Branded Content",
            "text_signal": True,
        },
    ]

    def fake_tier2(row):
        if "redirect-slug" in row["url"]:
            return {"status": "ok", "final_url": existing_url, "canonical_url": existing_url}
        return {"status": "ok", "final_url": row["url"], "explicit_disclosure": False, "text_snippet": row["body_text"]}

    def fake_tier3(row):
        if "bt-partner-feature" in row["url"]:
            return {"decision": "CONFIRMED_SPONSORED", "sponsor_names": ["PartnerBank"], "evidence": "Confirmed paid post"}
        return {"decision": "UNCERTAIN", "sponsor_names": [], "evidence": "No disclosure found"}

    rows, stats = hd.run_huginn_discovery(
        bq_client=None,
        window_start_utc=WIN_START,
        window_end_utc=WIN_END,
        existing_sponsors_map=existing_map,
        current_website_rows=[],
        deleted_ids={deleted_id},
        deleted_urls={deleted_url},
        fetch_fn=lambda: (mock_rows, {}),
        tier2_fn=fake_tier2,
        tier3_fn=fake_tier3,
    )

    assert stats["status"] == "SUCCESS"
    assert stats["skipped_unmonitored_publisher"] == 1
    assert stats["deleted_or_rejected"] == 1
    assert stats["uncertain_duplicates"] == 1
    assert stats["already_in_bim"] == 2  # existing_url + redirect-slug
    assert stats["skipped_invalid_or_pre2026_date"] == 2  # pre-2026 + None date
    assert stats["tier1_confirmed"] == 4
    assert stats["tier3_confirmed"] == 1
    assert stats["uncertain_skipped"] == 1
    assert stats["confirmed_sponsored"] == 5

    by_url = {r["content_url"]: r for r in rows}
    assert "https://straitstimes.com/business/missed-sginnovate" in by_url
    assert by_url["https://straitstimes.com/business/missed-sginnovate"]["sponsors_raw"] == ["SGInnovate"]
    assert by_url["https://straitstimes.com/business/missed-sginnovate"]["source_platform"] == ["website"]
    assert by_url["https://straitstimes.com/singapore/survey-methodology-2027"]["sponsors_raw"] == []
    assert by_url["https://mustsharenews.com/joint-collab"]["sponsors_raw"] == ["Brand Alpha", "Brand Beta"]
    assert by_url["https://businesstimes.com.sg/companies/bt-partner-feature"]["sponsors_raw"] == ["PartnerBank"]

    # Repeated execution idempotency: re-running with confirmed rows already merged yields 0 new rows
    updated_existing = dict(existing_map)
    for r in rows:
        updated_existing[r["record_id"]] = r
    rows_again, stats_again = hd.run_huginn_discovery(
        bq_client=None,
        window_start_utc=WIN_START,
        window_end_utc=WIN_END,
        existing_sponsors_map=updated_existing,
        current_website_rows=[],
        deleted_ids={deleted_id},
        deleted_urls={deleted_url},
        fetch_fn=lambda: (mock_rows, {}),
        tier2_fn=fake_tier2,
        tier3_fn=fake_tier3,
    )
    assert rows_again == []
    assert stats_again["confirmed_sponsored"] == 0


def test_huginn_unavailable_degrades_gracefully():
    def boom():
        raise RuntimeError("403 Access Denied: table huginn_social_monitoring.articles_table")

    rows, stats = hd.run_huginn_discovery(
        bq_client=None,
        window_start_utc=WIN_START,
        window_end_utc=WIN_END,
        existing_sponsors_map={},
        current_website_rows=[],
        deleted_ids=set(),
        deleted_urls=set(),
        fetch_fn=boom,
    )
    assert rows == []
    assert stats["status"] == "DEGRADED"
    assert "403 Access Denied" in stats["error"]


def test_huginn_social_connector_attribution_discovery_and_organic_filter():
    from normalizers.telegram_normalizer import enrich_telegram_sponsors_from_cta_articles

    mock_articles = [
        # Confirmed Tier-1 article missing footer sponsor name (real pattern for ST AIC/MINDEF/Tudor)
        {
            "url": "https://www.straitstimes.com/singapore/jobs/music-therapist-aic?utm_source=fb",
            "publisher": "straitstimes",
            "headline": "How music therapists help seniors find strength",
            "published_at": "2026-11-10T04:00:00Z",
            "body_text": "Branded Content\nFull story text here.",
            "text_signal": True,
        },
        # Photo credit line must NEVER be parsed as sponsor
        {
            "url": "https://www.straitstimes.com/featured/enterprise-sg-story",
            "publisher": "straitstimes",
            "headline": "Enterprise transformation",
            "published_at": "2026-11-11T04:00:00Z",
            "body_text": "This article was brought to you by \nPHOTOS and videos: SPH MEDIA LIMITED",
            "text_signal": True,
        },
    ]

    mock_posts = [
        # Explicit social disclosure matching AIC article (attributes missing sponsor)
        {
            "post_id": "fb_1",
            "social_platform": "Facebook",
            "profile": "The Straits Times",
            "post_time": "2026-11-10T06:00:00Z",
            "media_urls": "https://www.straitstimes.com/singapore/jobs/music-therapist-aic?utm_campaign=stfb",
            "caption": "Music therapy changes lives.\n\nBrought to you by the Agency for Integrated Care",
            "article_headline": "How music therapists help seniors find strength",
        },
        # Explicit social disclosure matching Enterprise SG article
        {
            "post_id": "fb_2",
            "social_platform": "Facebook",
            "profile": "The Straits Times",
            "post_time": "2026-11-11T06:00:00Z",
            "media_urls": "https://www.straitstimes.com/featured/enterprise-sg-story?utm_campaign=stfb",
            "caption": "Preparing SMEs for the future.\n\nBrought to you by Enterprise Singapore",
        },
        # Post-only missed article (e.g., CNA Luxury / Cartier absent from articles_table)
        {
            "post_id": "fb_3",
            "social_platform": "Facebook",
            "profile": "CNA",
            "post_time": "2026-11-12T06:00:00Z",
            "media_urls": "https://cnaluxury.channelnewsasia.com/experiences/cartier-wild-singapore-295901?utm_campaign=cnafb",
            "caption": "Inside the high jewellery exhibition.\n\nIn partnership with Cartier",
            "article_headline": "Cartier wild beauty",
        },
        # Editorial news prose containing "in partnership with" MUST NOT be treated as sponsored
        {
            "post_id": "fb_news_false_pos",
            "social_platform": "Facebook",
            "profile": "CNA",
            "post_time": "2026-11-12T07:00:00Z",
            "media_urls": "https://www.channelnewsasia.com/singapore/spf-meta-scams-6402031",
            "caption": "Meta removes 1,100 accounts in partnership with Singapore police after anti-scam blitz.",
        },
        # Static CDN proxy URL inside fbcdn must be ignored cleanly
        {
            "post_id": "fb_cdn",
            "social_platform": "Facebook",
            "profile": "Mothership.sg",
            "post_time": "2026-11-12T08:00:00Z",
            "media_urls": "https://external-iad3-2.xx.fbcdn.net/emg1/v/t13/123?url=https%3A%2F%2Fstatic.mothership.sg%2Fcover.jpg",
            "caption": "Brought to you by Grab",
        },
    ]

    def fake_social_t2(row):
        if "cartier-wild-singapore" in row["url"]:
            return {
                "status": "ok",
                "final_url": "https://cnaluxury.channelnewsasia.com/experiences/cartier-wild-singapore-295901",
                "canonical_url": "https://cnaluxury.channelnewsasia.com/experiences/cartier-wild-singapore-295901",
                "published_at": datetime(2026, 11, 12, 4, 0, tzinfo=timezone.utc),
                "explicit_disclosure": True,
                "disclosure_reason": "body_closing_disclosure",
                "sponsors": [],
                "text_snippet": "High jewellery showcase in partnership with Cartier.",
            }
        return {"status": "ok", "explicit_disclosure": False, "sponsors": []}

    social_hints: dict = {}
    rows, stats = hd.run_huginn_discovery(
        bq_client=None,
        window_start_utc=WIN_START,
        window_end_utc=WIN_END,
        existing_sponsors_map={},
        current_website_rows=[],
        deleted_ids=set(),
        deleted_urls=set(),
        fetch_fn=lambda: (mock_articles, {"bytes_billed": 1024, "bytes_processed": 2048, "query_count": 1}),
        social_fetch_fn=lambda: (mock_posts, {"bytes_billed": 512, "bytes_processed": 1024, "query_count": 1}),
        tier2_fn=fake_social_t2,
        out_social_hints=social_hints,
    )

    by_url = {r["content_url"]: r for r in rows}
    assert "https://straitstimes.com/singapore/jobs/music-therapist-aic" in by_url
    assert by_url["https://straitstimes.com/singapore/jobs/music-therapist-aic"]["sponsors_raw"] == ["Agency for Integrated Care"]
    assert by_url["https://straitstimes.com/featured/enterprise-sg-story"]["sponsors_raw"] == ["Enterprise Singapore"]
    assert "https://cnaluxury.channelnewsasia.com/experiences/cartier-wild-singapore-295901" in by_url
    assert by_url["https://cnaluxury.channelnewsasia.com/experiences/cartier-wild-singapore-295901"]["sponsors_raw"] == ["Cartier"]
    assert "https://channelnewsasia.com/singapore/spf-meta-scams-6402031" not in by_url

    assert stats["social_posts_scanned"] == 5
    assert stats["social_links_matched"] == 4
    assert stats["social_sponsored_links"] == 3
    assert stats["social_discovered_confirmed"] == 1
    assert stats["social_attributed_records"] == 3
    assert stats["bq_bytes_billed"] == 1536
    assert stats["bq_query_count"] == 2

    # Telegram CTA URL matching via Huginn social URL hints preserves sponsors_raw enrichment on preview copy
    tg_rows = [
        {"record_id": "telegram_1", "content_text": "Read now https://short.test/aic", "sponsors_raw": []},
    ]
    matched_n = enrich_telegram_sponsors_from_cta_articles(
        tg_rows,
        [],
        resolve_url_fn=lambda u: "https://www.straitstimes.com/singapore/jobs/music-therapist-aic?utm_source=tg",
        extra_url_sponsors=social_hints,
    )
    assert matched_n == 1
    assert tg_rows[0]["sponsors_raw"] == ["Agency for Integrated Care"]


def test_method_b_bidirectional_content_mapping():
    """Verify Method B bidirectional mapping (Article -> Social and Social -> Article) and sibling post linking."""
    existing_article_id = "straitstimes_1111222233334444"
    existing_map = {
        existing_article_id: {
            "record_id": existing_article_id,
            "publisher": "The Straits Times",
            "content_url": "https://straitstimes.com/singapore/education/mindef-scholarship",
            "title": "Empowering Future Leaders with MINDEF Scholarships",
            "sponsors_raw": ["MINDEF"],
            "published_at": "2026-11-10T04:00:00Z",
            "related_content": [],
        }
    }

    mock_clusters = [
        # Cluster 1: Direction 1 (BIM article -> companion FB and IG posts)
        {
            "cluster_id": "c_mindef_001",
            "cluster_title": "MINDEF Scholarship Campaign",
            "articles": [
                {
                    "article_id": "art_mindef_1",
                    "publisher": "straitstimes",
                    "url": "https://www.straitstimes.com/singapore/education/mindef-scholarship?utm_source=fb",
                    "headline": "Empowering Future Leaders with MINDEF Scholarships",
                    "published_at": datetime(2026, 11, 10, 4, 0, tzinfo=timezone.utc),
                }
            ],
            "posts": [
                {
                    "post_id": "fb_mindef_101",
                    "social_platform": "facebook",
                    "url": "https://facebook.com/straitstimes/posts/101",
                    "caption": "Explore opportunities with MINDEF scholarships. #sp #sponsored",
                    "post_time": datetime(2026, 11, 10, 5, 0, tzinfo=timezone.utc),
                },
                {
                    "post_id": "ig_mindef_102",
                    "social_platform": "instagram",
                    "url": "https://instagram.com/p/102",
                    "caption": "Future-ready careers start here with MINDEF scholarships.",
                    "post_time": datetime(2026, 11, 10, 6, 0, tzinfo=timezone.utc),
                }
            ]
        },
        # Cluster 2: Direction 2 (Sponsored Social Post -> Mapped Publisher Article)
        {
            "cluster_id": "c_tudor_002",
            "cluster_title": "Tudor Watchmaking Heritage",
            "articles": [
                {
                    "article_id": "art_tudor_2",
                    "publisher": "businesstimes",
                    "url": "https://www.businesstimes.com.sg/lifestyle/tudor-heritage-craftsmanship",
                    "headline": "Tudor: Precision watchmaking and timeless style",
                    "published_at": datetime(2026, 11, 12, 2, 0, tzinfo=timezone.utc),
                }
            ],
            "posts": [
                {
                    "post_id": "fb_tudor_201",
                    "social_platform": "facebook",
                    "url": "https://facebook.com/businesstimes/posts/201",
                    "caption": "Precision craftsmanship meets modern design. Brought to you by Tudor. #sp",
                    "post_time": datetime(2026, 11, 12, 3, 0, tzinfo=timezone.utc),
                }
            ]
        }
    ]

    discovered_posts, updated_articles, stats = hd.run_bidirectional_content_mapping(
        clusters=mock_clusters,
        confirmed_articles=[],
        existing_sponsors_map=existing_map,
        current_website_rows=[],
        deleted_ids=set(),
        deleted_urls=set(),
    )

    discovered_rows = discovered_posts + updated_articles

    # 1. Verification of companion social posts created (Direction 1)
    fb_mindef = next((r for r in discovered_rows if r["record_id"] == "facebook_fb_mindef_101"), None)
    assert fb_mindef is not None
    assert fb_mindef["publisher"] == "The Straits Times"
    assert "facebook" in fb_mindef["source_platform"]
    assert fb_mindef["sponsors_raw"] == ["MINDEF"]

    # Check that FB post links back to the article (PROMOTES_ARTICLE) and links to sibling IG post (SIBLING_POST)
    fb_rel_types = [rc["relationship_type"] for rc in fb_mindef["related_content"]]
    assert "PROMOTES_ARTICLE" in fb_rel_types
    assert "SIBLING_POST" in fb_rel_types

    ig_mindef = next((r for r in discovered_rows if r["record_id"] == "instagram_ig_mindef_102"), None)
    assert ig_mindef is not None
    assert ig_mindef["publisher"] == "The Straits Times"
    assert "instagram" in ig_mindef["source_platform"]

    # Check that the existing article in updated_articles was updated with PROMOTED_BY_POST links
    art_mindef = next((a for a in updated_articles if a["record_id"] == existing_article_id), None)
    assert art_mindef is not None
    art_rels = art_mindef["related_content"]
    assert len(art_rels) == 2
    assert all(rc["relationship_type"] == "PROMOTED_BY_POST" for rc in art_rels)
    rel_ids = [rc["related_record_id"] for rc in art_rels]
    assert "facebook_fb_mindef_101" in rel_ids
    assert "instagram_ig_mindef_102" in rel_ids

    # 2. Verification of Direction 2 (Sponsored Social Post -> Mapped Article)
    fb_tudor = next((r for r in discovered_rows if r["record_id"] == "facebook_fb_tudor_201"), None)
    assert fb_tudor is not None
    assert fb_tudor["publisher"] == "The Business Times"
    assert fb_tudor["sponsors_raw"] == ["Tudor"]

    # The mapped article was also discovered
    art_tudor = next((r for r in discovered_rows if "tudor-heritage-craftsmanship" in r.get("content_url", "")), None)
    assert art_tudor is not None
    assert art_tudor["publisher"] == "The Business Times"
    assert art_tudor["sponsors_raw"] == ["Tudor"]

    # Check reciprocal links between tudor article and tudor FB post
    assert any(rc["relationship_type"] == "PROMOTED_BY_POST" and rc["related_record_id"] == "facebook_fb_tudor_201" for rc in art_tudor["related_content"])
    assert any(rc["relationship_type"] == "PROMOTES_ARTICLE" and rc["related_record_id"] == art_tudor["record_id"] for rc in fb_tudor["related_content"])

    # 3. Telemetry stats
    assert stats["clusters_scanned"] == 2
    assert stats["article_to_social"] == 2
    assert stats["social_to_article"] == 1
    assert stats["total_posts_discovered"] == 3
    assert stats["total_links_created"] >= 6
    assert stats["by_platform"]["facebook"] == 2
    assert stats["by_platform"]["instagram"] == 1


def test_dedup_related_content():
    """Verify reciprocal link deduplication preserves unique relationships while eliminating duplicate targets."""
    raw_links = [
        {"related_record_id": "rec_1", "relationship_type": "PROMOTED_BY_POST", "platform": "Facebook"},
        {"related_record_id": "rec_1", "relationship_type": "PROMOTED_BY_POST", "platform": "Facebook"},
        {"related_record_id": "rec_2", "relationship_type": "PROMOTED_BY_POST", "platform": "Instagram"},
        {"related_record_id": "rec_1", "relationship_type": "SIBLING_POST", "platform": "Facebook"},
    ]
    deduped = hd._dedup_related_content(raw_links)
    assert len(deduped) == 3
    keys = [(x["related_record_id"], x["relationship_type"]) for x in deduped]
    assert ("rec_1", "PROMOTED_BY_POST") in keys
    assert ("rec_2", "PROMOTED_BY_POST") in keys
    assert ("rec_1", "SIBLING_POST") in keys


def test_validate_article_post_relationship_and_organic_exclusion():
    """Verify that broad episode co-clustering excludes organic editorial posts and unlinked posts from other publishers."""
    article = {
        "record_id": "st_test_123",
        "publisher": "The Straits Times",
        "content_url": "https://www.straitstimes.com/singapore/housing/hdb-bto-launch-nov-2026",
        "title": "HDB Nov 2026 BTO Launch Opens for Application",
        "sponsors_raw": ["Housing & Development Board"],
    }

    # Case 1: Post contains explicit article URL -> Valid (EXPLICIT_URL)
    post_explicit = {
        "url": "https://facebook.com/straitstimes/posts/888",
        "caption": "Check out the latest BTO options here: https://www.straitstimes.com/singapore/housing/hdb-bto-launch-nov-2026?utm_source=fb",
        "publisher": "straitstimes",
    }
    is_valid, method, note = hd.validate_article_post_relationship(
        post=post_explicit,
        article=article,
        article_sponsors=article["sponsors_raw"],
    )
    assert is_valid is True
    assert method == "EXPLICIT_URL"

    # Case 2: Post from same publisher mentions sponsor and has disclosure cue -> Valid (HUGINN_CLUSTER_VERIFIED)
    post_verified = {
        "url": "https://facebook.com/straitstimes/posts/889",
        "caption": "Explore new housing estates. Brought to you by Housing & Development Board. #sp",
        "publisher": "straitstimes",
    }
    is_valid, method, note = hd.validate_article_post_relationship(
        post=post_verified,
        article=article,
        article_sponsors=article["sponsors_raw"],
    )
    assert is_valid is True
    assert method == "HUGINN_CLUSTER_VERIFIED"

    # Case 3: Organic news post in same cluster (e.g. general news report, no link, no sponsor mention, no disclosure) -> Excluded!
    post_organic = {
        "url": "https://facebook.com/straitstimes/posts/890",
        "caption": "More than 5,000 flats launched across four estates in mature and non-mature towns today.",
        "publisher": "straitstimes",
    }
    is_valid, method, note = hd.validate_article_post_relationship(
        post=post_organic,
        article=article,
        article_sponsors=article["sponsors_raw"],
    )
    assert is_valid is False
    assert "Unverified" in note

    # Case 4: Post from a different publisher with no link -> Excluded!
    post_diff_pub = {
        "url": "https://facebook.com/cna/posts/999",
        "caption": "HDB launches new BTO sales exercise today with flats in Kallang/Whampoa.",
        "publisher": "channel newsasia",
    }
    is_valid, method, note = hd.validate_article_post_relationship(
        post=post_diff_pub,
        article=article,
        article_sponsors=article["sponsors_raw"],
    )
    assert is_valid is False

