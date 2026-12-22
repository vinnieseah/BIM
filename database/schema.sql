-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions
-- Dataset: asiaone-generative-ai.branded_content
-- ==============================================================================

-- 1. Sponsored Content Placements Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Deterministic hash ID (e.g. mothership_123, telegram_456)"),
  source_platform ARRAY<STRING> OPTIONS(description="Platforms where placement appeared (website, telegram, instagram, tiktok, facebook)"),
  content_type STRING OPTIONS(description="Format of content (article, telegram_post, video, carousel)"),
  publisher STRING OPTIONS(description="Publisher brand name (e.g. Mothership, 8days, CNA)"),
  content_url STRING OPTIONS(description="Original article or post link"),
  title STRING OPTIONS(description="Headline, article title, or post headline"),
  content_text STRING OPTIONS(description="Full text or representative excerpt of placement"),
  published_at TIMESTAMP OPTIONS(description="Publication timestamp in UTC"),
  published_end TIMESTAMP OPTIONS(description="Optional campaign expiration timestamp in UTC"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Raw extracted sponsor / advertiser entities from copy"),
  media_urls ARRAY<STRING> OPTIONS(description="Attached media assets, image URLs, or video links"),
  scraped_at TIMESTAMP OPTIONS(description="Pipeline ingestion timestamp in UTC"),
  review_status STRING OPTIONS(description="Analyst review state (pending, approved, rejected, edited)"),
  deleted_at TIMESTAMP OPTIONS(description="Soft deletion timestamp"),
  deleted_by STRING OPTIONS(description="Analyst identity who deleted record"),
  deletion_reason STRING OPTIONS(description="Reason for soft deletion"),
  meta_details JSON OPTIONS(description="Legacy metadata container"),
  related_content ARRAY<STRUCT<
    related_record_id STRING,
    relationship_type STRING,
    discovered_at TIMESTAMP
  >> OPTIONS(description="Cross-platform syndicated post links"),
  -- V3.0 Enhanced Metadata & Social Fields
  native_post_id STRING OPTIONS(description="Platform-native identifier (channel_id:message_id, post_id, etc.)"),
  native_url STRING OPTIONS(description="Direct permalink to native social post or article"),
  author_id STRING OPTIONS(description="Native channel / handle username (e.g. mothershipsg, eight_days)"),
  author_name STRING OPTIONS(description="Display name of author / channel"),
  sponsorship_evidence STRING OPTIONS(description="Original verbatim disclosure notice or byline"),
  disclosure_type STRING OPTIONS(description="Standardized disclosure category (explicit_tag, advertorial, commercial_collaboration)"),
  campaign_id STRING OPTIONS(description="Nullable cross-channel campaign cluster ID"),
  package_id STRING OPTIONS(description="Nullable commercial advertising package ID")
)
PARTITION BY DATE(published_at)
CLUSTER BY publisher, review_status;

-- 2. Industry Classification Output Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.industry_output` (
  output_id STRING NOT NULL OPTIONS(description="Unique UUID for classification entry"),
  record_id STRING NOT NULL OPTIONS(description="Foreign key to branded_content.sponsors.record_id"),
  resolved_sponsor_id STRING OPTIONS(description="Foreign key to dictionary.sponsor_id"),
  normalized_sponsor STRING OPTIONS(description="Authoritative canonical sponsor name"),
  final_industry STRING OPTIONS(description="Authoritative industry from 22-category taxonomy"),
  confidence_score FLOAT64 OPTIONS(description="Classification confidence (0.0 to 1.0)"),
  review_flag STRING OPTIONS(description="Human review routing flag ('No Review' or 'Resolve')"),
  method STRING OPTIONS(description="Classification tier (Tier 1: Safe Exact Match, Tier 2: Candidate Stripped, Tier 3: RapidFuzz, Tier 4: Grounded AI)"),
  processed_at TIMESTAMP OPTIONS(description="Timestamp when classification was processed"),
  resolution_status STRING OPTIONS(description="Resolution state (resolved, pending, overridden)")
)
CLUSTER BY record_id, final_industry, review_flag;

-- 3. Sponsored Post Performance Metrics Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsored_post_metrics` (
  observation_id STRING NOT NULL OPTIONS(description="Unique UUID for metric observation"),
  post_id STRING NOT NULL OPTIONS(description="Foreign key to sponsors.record_id or native_post_id"),
  platform STRING NOT NULL OPTIONS(description="Source platform (telegram, etc.)"),
  checkpoint_interval STRING NOT NULL OPTIONS(description="Target tracking interval (1h, 3h, 8h, 24h, 48h)"),
  captured_at TIMESTAMP NOT NULL OPTIONS(description="Timestamp when metrics were recorded"),
  views INT64 OPTIONS(description="Post view count at checkpoint"),
  forwards INT64 OPTIONS(description="Post forward / share count at checkpoint"),
  reactions INT64 OPTIONS(description="Post reaction count at checkpoint"),
  status STRING OPTIONS(description="Checkpoint status (captured, due, pending, expired)"),
  view_velocity_per_hour FLOAT64 OPTIONS(description="Hourly view rate since publication or previous checkpoint")
)
CLUSTER BY post_id, checkpoint_interval;

-- 4. Authoritative Sponsor Dictionary Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Primary UUID for sponsor"),
  true_name STRING NOT NULL OPTIONS(description="Canonical authoritative brand name"),
  primary_industry STRING NOT NULL OPTIONS(description="Authoritative primary industry"),
  aliases ARRAY<STRING> OPTIONS(description="Known commercial aliases and trade names"),
  combined_name_pool ARRAY<STRING> OPTIONS(description="Combined search and candidate tokens"),
  subsumed_under_id STRING OPTIONS(description="Optional parent brand sponsor_id"),
  is_event BOOLEAN OPTIONS(description="Flag indicating if brand represents an event / campaign"),
  entity_type STRING OPTIONS(description="Brand entity type"),
  legal_name STRING OPTIONS(description="Registered legal business name"),
  sub_industry STRING OPTIONS(description="Detailed sector sub-industry"),
  verification_status STRING OPTIONS(description="Dictionary verification state"),
  supporting_evidence STRING OPTIONS(description="Research notes or official registration links"),
  updated_at TIMESTAMP OPTIONS(description="Last modified timestamp")
)
CLUSTER BY sponsor_id, primary_industry;

-- ==============================================================================
-- 5. Production Dashboard Views
-- ==============================================================================

-- 5.1 Main Dashboard Unified Content View (v_dashboard_content)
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

-- 5.2 Social & Telegram Performance Metrics View (v_sponsored_performance)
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

