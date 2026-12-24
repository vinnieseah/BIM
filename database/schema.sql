-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions (Consolidated 5 Physical Tables)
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
  post_url STRING OPTIONS(description="Public Telegram message link (e.g. https://t.me/cnalatest/12345)"),
  message_id INT64 OPTIONS(description="Telegram native message sequence ID"),
  published_at TIMESTAMP OPTIONS(description="Native message publication timestamp UTC"),
  text STRING OPTIONS(description="Full text caption or message content"),
  views INT64 OPTIONS(description="Views recorded at ingestion time"),
  forwards INT64 OPTIONS(description="Forwards recorded at ingestion time"),
  reactions_count INT64 OPTIONS(description="Sum of reactions recorded at ingestion time"),
  media_urls ARRAY<STRING> OPTIONS(description="Attached media file links or photo hashes"),
  raw_data JSON OPTIONS(description="Raw Telegram message JSON payload"),
  apify_task_id STRING OPTIONS(description="Legacy ingestion task identifier if applicable"),
  apify_run_id STRING OPTIONS(description="Legacy ingestion run identifier if applicable"),
  apify_dataset_id STRING OPTIONS(description="Legacy ingestion dataset identifier if applicable"),
  loaded_at TIMESTAMP NOT NULL OPTIONS(description="Initial pipeline ingestion timestamp UTC"),
  channel_id STRING OPTIONS(description="Telegram native channel integer ID as string"),
  publisher STRING OPTIONS(description="Canonical news publisher brand (e.g. CNA, Mothership)"),
  destination_urls ARRAY<STRING> OPTIONS(description="Resolved unshortened destination URLs extracted from message links/buttons"),
  is_sponsored BOOLEAN OPTIONS(description="Boolean flag indicating commercial sponsorship"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Extracted raw advertiser or sponsor candidate names"),
  sponsorship_evidence STRING OPTIONS(description="Verbatim text evidence or disclosure tag justifying commercial classification"),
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

-- 3. Unified Operations & Audit Log Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.operations_log` (
  event_id STRING NOT NULL OPTIONS(description="Unique event identifier (UUID or run token)"),
  event_type STRING NOT NULL OPTIONS(description="Event classification ('ingestion_run', 'resolution_audit', 'dictionary_update', 'dictionary_merge', 'dictionary_delete', 'record_delete', etc.)"),
  timestamp TIMESTAMP NOT NULL OPTIONS(description="Event occurrence timestamp in UTC"),
  actor STRING OPTIONS(description="User or system service that triggered the event"),
  status STRING OPTIONS(description="Execution or resolution status ('SUCCESS', 'FAILED', 'PARTIAL_SUCCESS', 'RESOLVED', 'REASSIGNED', 'DELETED')"),
  target_id STRING OPTIONS(description="Primary entity identifier (sponsor_id, record_id, pipeline mode)"),
  affected_record_ids ARRAY<STRING> OPTIONS(description="List of placement record IDs modified by this operation"),
  duration_seconds FLOAT64 OPTIONS(description="Execution duration in seconds for pipeline tasks"),
  workflow_execution_id STRING OPTIONS(description="Cloud Workflows execution ID if invoked via orchestrator"),
  execution_type STRING OPTIONS(description="Execution context ('scheduled', 'manual', 'backfill')"),
  details_json JSON OPTIONS(description="Structured event metadata, Apify stats, telemetry, or audit details"),
  error_message STRING OPTIONS(description="Failure details or stack trace if status != SUCCESS")
)
PARTITION BY DATE(timestamp)
CLUSTER BY event_type, status;


-- ==============================================================================
-- DATASET: branded_content (Location: asia-southeast1)
-- ==============================================================================

-- 4. Master Unified Sponsored Placements & Classifications Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Deterministic hash ID (e.g. mothership_123, telegram_456, web_789)"),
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
  review_status STRING OPTIONS(description="Analyst review state (Pending, Completed, Approved, Rejected, Edited)"),
  deleted_at TIMESTAMP OPTIONS(description="Soft deletion timestamp"),
  deleted_by STRING OPTIONS(description="Analyst identity who deleted record"),
  deletion_reason STRING OPTIONS(description="Reason for soft deletion"),
  meta_details STRUCT<
    meta_ad_id STRING,
    page_name STRING,
    page_about STRING,
    display_format STRING,
    is_active BOOLEAN,
    publisher_platform STRING,
    spend_json STRING,
    reach_estimate_json STRING,
    apify_dataset_id STRING,
    apify_run_id STRING,
    apify_task_id STRING,
    apify_actor_id STRING,
    loaded_at TIMESTAMP,
    source_raw_json STRING,
    last_seen_active_at TIMESTAMP,
    inactive_detected_at TIMESTAMP
  > OPTIONS(description="Legacy metadata container"),
  related_content STRUCT<
    related_record_id STRING,
    related_url STRING,
    platform STRING,
    publisher STRING,
    relationship_type STRING,
    discovery_method STRING,
    title STRING,
    discovered_at TIMESTAMP
  > OPTIONS(description="Cross-platform syndicated post links"),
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
  manual_correction STRING OPTIONS(description="Analyst manual override description or sponsor name"),
  resolved_sponsor_id STRING OPTIONS(description="Primary resolved sponsor ID referencing dictionary.sponsor_id"),
  normalized_sponsor STRING OPTIONS(description="Primary resolved canonical sponsor name"),
  final_industry STRING OPTIONS(description="Primary resolved industry from 22-category taxonomy"),
  confidence_score FLOAT64 OPTIONS(description="Primary classification confidence score (0.0 to 1.0)"),
  review_flag STRING OPTIONS(description="Analyst review routing flag ('No Review' or 'Resolve')"),
  method STRING OPTIONS(description="Classification tier (Tier 1: Safe Exact Match, Tier 2: Candidate Stripped, Tier 3: RapidFuzz, Tier 4: Grounded AI, human_review_*)"),
  resolution_status STRING OPTIONS(description="Resolution state ('resolved', 'pending', 'unresolved')"),
  classified_at TIMESTAMP OPTIONS(description="Timestamp when classification was processed or updated"),
  classifications ARRAY<STRUCT<
    output_id STRING,
    resolved_sponsor_id STRING,
    normalized_sponsor STRING,
    final_industry STRING,
    confidence_score FLOAT64,
    review_flag STRING,
    method STRING,
    resolution_status STRING,
    processed_at TIMESTAMP
  >> OPTIONS(description="Complete array of sponsor classifications preserving multi-sponsor placements")
)
PARTITION BY DATE(published_at)
CLUSTER BY publisher, review_status;

-- 5. Authoritative Advertiser Dictionary Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Primary UUID for sponsor"),
  true_name STRING NOT NULL OPTIONS(description="Canonical authoritative brand name"),
  aliases ARRAY<STRING> OPTIONS(description="Known commercial aliases and trade names"),
  primary_industry STRING NOT NULL OPTIONS(description="Authoritative primary industry from 22-category taxonomy"),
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

-- ==============================================================================
-- PHYSICAL TABLES ARCHITECTURE SUMMARY (Strictly 5 Physical Tables):
--
-- Dataset: branded_content (asia-southeast1)
-- 1. `sponsors` — All sponsored placements, sponsorship evidence, resolved sponsor identities,
--                 industry classifications, review status, campaign IDs, package IDs,
--                 and multi-sponsor classifications array.
-- 2. `dictionary` — Canonical advertisers, aliases, industries, corporate hierarchy, and domain metadata.
--
-- Dataset: raw_ingestion (US)
-- 3. `telegram_posts` — Master raw Telegram posts and ingestion state.
-- 4. `telegram_metrics` — Engagement observations and 5-checkpoint history (1h, 3h, 8h, 24h, 48h).
-- 5. `operations_log` — Unified operational events, ingestion runs, review actions, and dictionary audit trail.
--
-- Note: Views, materialized views, duplicate staging tables, and separate classification/audit
-- tables (such as industry_output, ingestion_runs, resolution_audit_log, v_dashboard_content)
-- have been completely eliminated.
-- ==============================================================================
