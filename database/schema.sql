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
