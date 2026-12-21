-- ==============================================================================
-- BIM V3.0 BigQuery View Definitions
-- ==============================================================================

-- 1. Main Dashboard Unified Content View (v_dashboard_content)
CREATE OR REPLACE VIEW `asiaone-generative-ai.branded_content.v_dashboard_content` AS
WITH parent_lookup AS (
  SELECT
    child.sponsor_id AS child_sponsor_id,
    ARRAY_AGG(p.sponsor_id ORDER BY p.sponsor_id ASC) AS parent_ids,
    ARRAY_AGG(COALESCE(NULLIF(TRIM(p.true_name), ''), p.sponsor_id) ORDER BY p.sponsor_id ASC) AS parent_names,
    ARRAY_AGG(
      STRUCT(
        p.sponsor_id,
        NULLIF(TRIM(p.true_name), '') AS true_name,
        p.primary_industry,
        'OWNED_BY' AS relationship_type
      )
      ORDER BY p.sponsor_id ASC
    ) AS parents
  FROM `asiaone-generative-ai.branded_content.dictionary` AS child,
  UNNEST(child.parent_ids) AS pid
  INNER JOIN `asiaone-generative-ai.branded_content.dictionary` AS p
    ON pid = p.sponsor_id
  GROUP BY child.sponsor_id
),
io_deduped AS (
  SELECT *
  FROM `asiaone-generative-ai.branded_content.industry_output`
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY record_id, COALESCE(resolved_sponsor_id, normalized_sponsor)
    ORDER BY processed_at DESC
  ) = 1
)
SELECT
    s.record_id,
    s.source_platform AS source_platform_raw,
    CASE
        WHEN 'telegram' IN UNNEST(s.source_platform) THEN 'Telegram'
        WHEN 'website' IN UNNEST(s.source_platform) THEN 'Website'
        WHEN 'instagram' IN UNNEST(s.source_platform) THEN 'Instagram'
        WHEN 'tiktok' IN UNNEST(s.source_platform) THEN 'TikTok'
        WHEN 'facebook' IN UNNEST(s.source_platform) THEN 'Facebook'
        ELSE 'Website'
    END AS dashboard_platform,
    s.content_type,
    CASE
        WHEN s.publisher = 'CNA TODAY' THEN 'CNA'
        WHEN s.publisher IN ('8days', '8Days', '8 Days') THEN '8days'
        ELSE s.publisher
    END AS publisher,
    s.content_url,
    s.title,
    s.content_text,
    s.published_at,
    DATE(s.published_at, 'Asia/Singapore') AS published_date,
    DATETIME(s.published_at, 'Asia/Singapore') AS published_datetime_sgt,
    s.published_end,
    s.sponsors_raw,
    s.related_content,
    ARRAY_TO_STRING(s.media_urls, ' | ') AS media_urls,
    ARRAY_LENGTH(s.media_urls) AS media_count,
    s.scraped_at,
    s.review_status,
    s.deleted_at,
    s.deleted_by,
    s.deletion_reason,

    -- V3.0 Native Post & Sponsorship Evidence Fields
    s.native_post_id,
    s.native_url,
    s.author_id,
    s.author_name,
    s.sponsorship_evidence,
    s.disclosure_type,
    s.campaign_id,
    s.package_id,

    -- Backward Compatibility Fields for Legacy Dashboard Components
    CAST(NULL AS STRING) AS meta_ad_id,
    s.publisher AS page_name,
    s.content_type AS display_format,
    'article' AS format,
    FALSE AS is_active,
    'INACTIVE' AS lifecycle_state,
    DATE(s.published_at, 'Asia/Singapore') AS effective_end_date,
    1 AS campaign_duration_days,

    -- Classification & Taxonomy Fields
    io.output_id,
    io.resolved_sponsor_id,
    COALESCE(NULLIF(TRIM(d.true_name), ''), io.normalized_sponsor) AS normalized_sponsor,
    CASE
        WHEN NULLIF(TRIM(d.primary_industry), '') IS NOT NULL AND d.primary_industry NOT IN ('nan', 'none', 'null', 'Unclassified') THEN d.primary_industry
        WHEN io.final_industry IN ('nan', 'none', 'null', 'Unclassified') THEN NULL
        ELSE io.final_industry
    END AS final_industry,
    io.confidence_score,
    io.method,
    io.review_flag,
    io.processed_at,
    d.is_event,
    COALESCE(NULLIF(TRIM(d.entity_type), ''), IF(d.is_event = TRUE, 'EVENT', 'COMPANY')) AS entity_type,
    NULLIF(TRIM(d.legal_name), '') AS legal_name,
    NULLIF(TRIM(d.sub_industry), '') AS sub_industry,
    COALESCE(NULLIF(TRIM(d.verification_status), ''), 'VERIFIED') AS verification_status,
    IFNULL(pl.parent_ids, CAST([] AS ARRAY<STRING>)) AS parent_ids,
    IFNULL(pl.parent_names, CAST([] AS ARRAY<STRING>)) AS parent_names,
    IFNULL(
      pl.parents,
      CAST([] AS ARRAY<STRUCT<sponsor_id STRING, true_name STRING, primary_industry STRING, relationship_type STRING>>)
    ) AS parents,
    pl.parent_ids[SAFE_OFFSET(0)] AS subsumed_under_id,
    (pl.parent_ids IS NOT NULL AND ARRAY_LENGTH(pl.parent_ids) > 0) AS sponsor_is_child,
    pl.parent_ids[SAFE_OFFSET(0)] AS parent_sponsor_id,
    pl.parent_names[SAFE_OFFSET(0)] AS parent_sponsor_name,
    pl.parents[SAFE_OFFSET(0)].primary_industry AS parent_primary_industry

FROM `asiaone-generative-ai.branded_content.sponsors` s
LEFT JOIN io_deduped io
  ON s.record_id = io.record_id
LEFT JOIN `asiaone-generative-ai.branded_content.dictionary` d
  ON io.resolved_sponsor_id = d.sponsor_id
LEFT JOIN parent_lookup pl
  ON io.resolved_sponsor_id = pl.child_sponsor_id
WHERE s.deleted_at IS NULL;

-- 2. Social & Telegram Performance Metrics View (v_sponsored_performance)
CREATE OR REPLACE VIEW `asiaone-generative-ai.branded_content.v_sponsored_performance` AS
WITH latest_metrics AS (
  SELECT
    post_id,
    checkpoint_interval,
    views,
    forwards,
    reactions,
    status,
    view_velocity_per_hour,
    captured_at,
    ROW_NUMBER() OVER (PARTITION BY post_id ORDER BY captured_at DESC) AS rn
  FROM `asiaone-generative-ai.branded_content.sponsored_post_metrics`
)
SELECT
  c.record_id,
  c.publisher,
  c.dashboard_platform,
  c.title,
  c.content_url,
  c.published_at,
  c.normalized_sponsor,
  c.final_industry,
  c.sponsorship_evidence,
  m.checkpoint_interval AS latest_checkpoint,
  m.views,
  m.forwards,
  m.reactions,
  m.status AS checkpoint_status,
  m.view_velocity_per_hour,
  m.captured_at AS metrics_captured_at
FROM `asiaone-generative-ai.branded_content.v_dashboard_content` c
LEFT JOIN latest_metrics m
  ON (c.record_id = m.post_id OR c.native_post_id = m.post_id) AND m.rn = 1;
