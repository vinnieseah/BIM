-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions
-- Datasets:
--   - asiaone-generative-ai.raw_ingestion (Location: US)
--   - asiaone-generative-ai.branded_content (Location: asia-southeast1)
-- ==============================================================================

-- ==============================================================================
-- DATASET: raw_ingestion (Location: US)
-- ==============================================================================

-- 1. Master Raw Telegram Posts Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_posts` (
  post_id STRING NOT NULL OPTIONS(description="Unique deterministic identifier (telegram_{channel_id}_{message_id})"),
  channel STRING OPTIONS(description="Channel username handle (e.g. cnalatest, mothershipsg)"),
  channel_id STRING OPTIONS(description="Telegram native channel integer ID as string"),
  message_id INT64 OPTIONS(description="Telegram native message sequence ID"),
  publisher STRING OPTIONS(description="Canonical news publisher brand (e.g. CNA, Mothership)"),
  post_url STRING OPTIONS(description="Public Telegram message link (e.g. https://t.me/cnalatest/12345)"),
  published_at TIMESTAMP OPTIONS(description="Native message publication timestamp UTC"),
  text STRING OPTIONS(description="Full text caption or message content"),
  views INT64 OPTIONS(description="Views recorded at ingestion time"),
  forwards INT64 OPTIONS(description="Forwards recorded at ingestion time"),
  reactions_count INT64 OPTIONS(description="Sum of reactions recorded at ingestion time"),
  media_urls ARRAY<STRING> OPTIONS(description="Attached media file links or photo hashes"),
  destination_urls ARRAY<STRING> OPTIONS(description="Resolved unshortened destination URLs extracted from message links/buttons"),
  is_sponsored BOOLEAN OPTIONS(description="Boolean flag indicating commercial sponsorship"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Extracted raw advertiser or sponsor candidate names"),
  sponsorship_evidence STRING OPTIONS(description="Verbatim text evidence or disclosure tag justifying commercial classification"),
  raw_data JSON OPTIONS(description="Raw Telegram message JSON payload"),
  apify_task_id STRING OPTIONS(description="Legacy ingestion task identifier if applicable"),
  apify_run_id STRING OPTIONS(description="Legacy ingestion run identifier if applicable"),
  apify_dataset_id STRING OPTIONS(description="Legacy ingestion dataset identifier if applicable"),
  loaded_at TIMESTAMP NOT NULL OPTIONS(description="Initial pipeline ingestion timestamp UTC"),
  updated_at TIMESTAMP OPTIONS(description="Last record update timestamp UTC")
)
PARTITION BY DATE(published_at)
CLUSTER BY channel, is_sponsored;

-- 2. Timestamped Engagement Metrics Observations Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_metrics` (
  record_id STRING NOT NULL OPTIONS(description="Unique observation ID (metrics_{channel}_{message_id}_{checkpoint})"),
  native_post_id STRING OPTIONS(description="Channel ID and Message ID composite ({channel_id}:{message_id})"),
  channel STRING NOT NULL OPTIONS(description="Channel username handle"),
  message_id INT64 NOT NULL OPTIONS(description="Native message ID"),
  checkpoint STRING NOT NULL OPTIONS(description="Target tracking interval (1h, 3h, 8h, 24h, 48h)"),
  captured_at TIMESTAMP NOT NULL OPTIONS(description="Exact UTC timestamp when metrics were collected from MTProto"),
  post_age_seconds INT64 OPTIONS(description="Actual age in seconds between published_at and captured_at"),
  views INT64 OPTIONS(description="Native post views at checkpoint (NULL if unavailable, never 0)"),
  reactions INT64 OPTIONS(description="Native reaction count at checkpoint (NULL if unavailable)"),
  forwards INT64 OPTIONS(description="Native forward count at checkpoint (NULL if unavailable)"),
  comments INT64 OPTIONS(description="Native comment count at checkpoint (NULL if unavailable)"),
  status STRING OPTIONS(description="Observation status ('captured', 'missed', 'expired')")
)
PARTITION BY DATE(captured_at)
CLUSTER BY channel, checkpoint;

-- 3. Metrics Ingestion Table: raw_ingestion.telegram_metrics
-- Note: Views have been eliminated. Pipelines and dashboard query this physical table directly.


-- ==============================================================================
-- DATASET: branded_content (Location: asia-southeast1)
-- ==============================================================================

-- 4. Unified Master Sponsored Content Table (Website & Telegram)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Deterministic hash ID (e.g. mothership_123, telegram_456)"),
  source_platform ARRAY<STRING> OPTIONS(description="Platform array (website, telegram)"),
  content_type STRING OPTIONS(description="Format of content (article, telegram_post)"),
  publisher STRING OPTIONS(description="Canonical publisher name (e.g. Mothership, 8days, CNA)"),
  content_url STRING OPTIONS(description="Original article or post permalink"),
  title STRING OPTIONS(description="Headline or post title"),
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
  native_post_id STRING OPTIONS(description="Platform-native identifier (channel_id:message_id, post_id)"),
  native_url STRING OPTIONS(description="Direct permalink to native social post or article"),
  author_id STRING OPTIONS(description="Native channel handle username (e.g. mothershipsg, cnalatest)"),
  author_name STRING OPTIONS(description="Display name of author / channel"),
  sponsorship_evidence STRING OPTIONS(description="Original verbatim disclosure notice or byline"),
  disclosure_type STRING OPTIONS(description="Standardized disclosure category (explicit_tag, advertorial, commercial_collaboration)"),
  campaign_id STRING OPTIONS(description="Nullable cross-channel campaign cluster ID"),
  package_id STRING OPTIONS(description="Nullable commercial advertising package ID"),
  sponsorship_status STRING OPTIONS(description="Sponsorship confidence: confirmed, potential, editorial"),
  review_reason STRING OPTIONS(description="Reason item was flagged for manual review"),
  manual_correction STRING OPTIONS(description="Analyst manual override description or sponsor name")
)
PARTITION BY DATE(published_at)
CLUSTER BY publisher, review_status;

-- 5. Authoritative Advertiser Dictionary Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Primary UUID for sponsor"),
  true_name STRING NOT NULL OPTIONS(description="Canonical authoritative brand name"),
  primary_industry STRING NOT NULL OPTIONS(description="Authoritative primary industry from 22-category taxonomy"),
  aliases ARRAY<STRING> OPTIONS(description="Known commercial aliases and trade names"),
  combined_name_pool ARRAY<STRING> OPTIONS(description="Combined search and candidate tokens"),
  subsumed_under_id STRING OPTIONS(description="Optional parent brand sponsor_id"),
  is_event BOOLEAN OPTIONS(description="Flag indicating if brand represents an event / campaign"),
  entity_type STRING OPTIONS(description="Brand entity type (COMPANY, EVENT, GOVERNMENT, etc.)"),
  legal_name STRING OPTIONS(description="Registered legal business name"),
  sub_industry STRING OPTIONS(description="Detailed sector sub-industry"),
  verification_status STRING OPTIONS(description="Dictionary verification state ('VERIFIED', 'PENDING')"),
  supporting_evidence STRING OPTIONS(description="Research notes or official registration links"),
  updated_at TIMESTAMP OPTIONS(description="Last modified timestamp UTC"),
  parent_ids ARRAY<STRING> OPTIONS(description="Parent corporate sponsor_ids"),
  verified_domains ARRAY<STRING> OPTIONS(description="Official website domains and social handles"),
  manual_correction STRING OPTIONS(description="Notes on manual additions or overrides")
)
CLUSTER BY sponsor_id, primary_industry;

-- 6. Classified Placements & Industry Output Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.industry_output` (
  output_id STRING NOT NULL OPTIONS(description="Unique UUID for classification entry"),
  record_id STRING NOT NULL OPTIONS(description="Foreign key to branded_content.sponsors.record_id"),
  resolved_sponsor_id STRING OPTIONS(description="Foreign key to dictionary.sponsor_id"),
  normalized_sponsor STRING OPTIONS(description="Authoritative canonical sponsor name"),
  final_industry STRING OPTIONS(description="Authoritative industry from 22-category taxonomy"),
  confidence_score FLOAT64 OPTIONS(description="Classification confidence (0.0 to 1.0)"),
  review_flag STRING OPTIONS(description="Human review routing flag ('No Review' or 'Resolve')"),
  method STRING OPTIONS(description="Classification tier (Tier 1: Safe Exact Match, Tier 2: Candidate Stripped, Tier 3: RapidFuzz, Tier 4: Grounded AI)"),
  processed_at TIMESTAMP NOT NULL OPTIONS(description="Timestamp when classification was processed"),
  resolution_status STRING OPTIONS(description="Resolution state (resolved, pending, overridden)"),
  campaign_id STRING OPTIONS(description="Nullable cross-channel campaign cluster ID"),
  package_id STRING OPTIONS(description="Nullable commercial advertising package ID")
)
CLUSTER BY record_id, final_industry, review_flag;

-- ==============================================================================
-- OPERATIONAL & AUDIT TABLES (Dataset: raw_ingestion, Location: US)
-- ==============================================================================

-- 7. Pipeline Ingestion Runs Execution Log Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.ingestion_runs` (
  pipeline_run_id STRING NOT NULL OPTIONS(description="Unique pipeline execution identifier (UUID or run token)"),
  mode STRING OPTIONS(description="Pipeline execution mode (all, website, telegram, classify, campaigns, track-telegram)"),
  window_start TIMESTAMP OPTIONS(description="Reporting window start timestamp UTC"),
  window_end TIMESTAMP OPTIONS(description="Reporting window end timestamp UTC"),
  meta_window_start TIMESTAMP OPTIONS(description="Metadata window start timestamp UTC"),
  meta_window_end TIMESTAMP OPTIONS(description="Metadata window end timestamp UTC"),
  website_stats_json JSON OPTIONS(description="Detailed per-publisher website ingestion execution metrics"),
  meta_stats_json JSON OPTIONS(description="Metadata execution statistics JSON"),
  telegram_stats_json JSON OPTIONS(description="Detailed Telegram channel ingestion metrics"),
  status STRING OPTIONS(description="Execution outcome status (SUCCESS, PARTIAL_SUCCESS, FAILED)"),
  started_at TIMESTAMP OPTIONS(description="Pipeline run start timestamp UTC"),
  completed_at TIMESTAMP OPTIONS(description="Pipeline run completion timestamp UTC"),
  error_message STRING OPTIONS(description="Error or failure reason message if run failed"),
  apify_runs_json JSON OPTIONS(description="Detailed Apify run IDs and dataset mappings"),
  workflow_execution_id STRING OPTIONS(description="Cloud Workflows execution ID if invoked via GCP orchestrator"),
  execution_type STRING OPTIONS(description="Execution trigger context (scheduled, manual, backfill)"),
  telemetry_json JSON OPTIONS(description="Telemetry and performance diagnostic payload")
);

-- 8. Resolution Audit Log Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.resolution_audit_log` (
  audit_id STRING NOT NULL OPTIONS(description="Unique audit record identifier (UUID)"),
  event_type STRING NOT NULL OPTIONS(description="Audit event classification (HITL_RESOLVE, DICTIONARY_OVERRIDE, RECORD_DELETE)"),
  actor STRING OPTIONS(description="User or system identity that executed the action"),
  sponsor_id STRING OPTIONS(description="Associated sponsor UUID from branded_content.dictionary"),
  affected_record_ids ARRAY<STRING> OPTIONS(description="Array of affected placement record_ids"),
  details_json STRING OPTIONS(description="JSON-encoded event details, before/after values, and justifications"),
  created_at TIMESTAMP OPTIONS(description="Audit event creation timestamp UTC")
);

-- ==============================================================================
-- PHYSICAL TABLES ARCHITECTURE (7 Physical Tables):
--
-- 5 Core Production Serving & Intelligence Tables:
-- 1. raw_ingestion.telegram_posts (US) - Master raw Telegram posts
-- 2. raw_ingestion.telegram_metrics (US) - Timestamped checkpoint metrics (1h, 3h, 8h, 24h, 48h)
-- 3. branded_content.sponsors (asia-southeast1) - Master unified sponsored placements table
-- 4. branded_content.dictionary (asia-southeast1) - Authoritative advertiser & brand dictionary
-- 5. branded_content.industry_output (asia-southeast1) - Classified placements & 22-industry taxonomy
--
-- 2 Operational & Audit Tables:
-- 6. raw_ingestion.ingestion_runs (US) - Pipeline execution tracking and per-publisher run telemetry
-- 7. raw_ingestion.resolution_audit_log (US) - Human-in-the-loop and dictionary resolution audit trail
--
-- Note: BigQuery views (such as v_dashboard_content, v_sponsored_performance, and
-- sponsored_post_metrics) have been eliminated. Dashboard and pipelines query the
-- physical tables directly via optimized joins and CTEs.
-- ==============================================================================
