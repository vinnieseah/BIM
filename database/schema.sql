-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions (Consolidated 5 Physical Tables)
-- Location: asia-southeast1 (Singapore)
-- Datasets:
--   - asiaone-generative-ai.branded_content (Location: asia-southeast1)
--   - asiaone-generative-ai.raw_ingestion (Location: asia-southeast1)
--
-- Authoritative architecture: Exactly 5 permanent physical tables.
-- Zero staging tables, zero temporary tables, zero materialized views.
-- Total columns across 5 tables: 59 columns.
-- ==============================================================================

-- ==============================================================================
-- DATASET: branded_content (Location: asia-southeast1)
-- ==============================================================================

-- 1. Authoritative Advertiser Dictionary Table (6 columns)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Authoritative unique entity identifier (format: SP0001, SP0002...)"),
  true_name STRING NOT NULL OPTIONS(description="Canonical display name of the sponsor with proper capitalization and branding"),
  aliases ARRAY<STRING> OPTIONS(description="Array of alternate brand names, colloquial spellings, and historical aliases"),
  primary_industry STRING OPTIONS(description="Authoritative primary industry (strictly one of 22 BIM canonical industries)"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when entity record was last modified in UTC"),
  parent_sponsor_id STRING OPTIONS(description="Primary parent sponsor ID for direct child-to-parent corporate hierarchy rollup")
)
CLUSTER BY sponsor_id, primary_industry;

-- 2. Master Unified Sponsored Placements & Classifications Table (14 columns)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Authoritative unique placement identifier (format: prefix_hash)"),
  content_type STRING OPTIONS(description="Content presentation format (e.g., article, video, image, post, carousel)"),
  publisher STRING OPTIONS(description="Canonical publisher name (one of 9 monitored Singapore news outlets)"),
  content_url STRING OPTIONS(description="Canonical public URL of the published sponsored placement"),
  title STRING OPTIONS(description="Headline or primary title of the sponsored article or post"),
  content_text STRING OPTIONS(description="Extracted article body text, post caption, or message transcript"),
  published_at TIMESTAMP OPTIONS(description="Original publication timestamp in UTC"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Array of raw sponsor names, tags, or disclosure mentions extracted from source"),
  scraped_at TIMESTAMP OPTIONS(description="Timestamp when the placement was initially ingested by crawler in UTC"),
  review_status STRING OPTIONS(description="HITL analyst review workflow status: pending, in_review, or completed"),
  deleted_at TIMESTAMP OPTIONS(description="Timestamp of soft-deletion in UTC; NULL for active placements"),
  sponsorship_evidence STRING OPTIONS(description="Specific disclosure phrase, badge, or tag confirming sponsorship"),
  classifications ARRAY<STRUCT<
    output_id STRING OPTIONS(description="Unique identifier for this classification instance"),
    resolved_sponsor_id STRING OPTIONS(description="Dictionary sponsor ID (SPxxxx) if mapped to registered entity"),
    normalized_sponsor STRING OPTIONS(description="Canonical sponsor brand name for this classification"),
    final_industry STRING OPTIONS(description="Assigned canonical industry (one of 22 BIM taxonomy categories)"),
    confidence_score FLOAT64 OPTIONS(description="Classification confidence score (0.0 to 1.0)"),
    review_flag STRING OPTIONS(description="Review triage flag for this classification instance: Done, Resolve, Needs Review"),
    method STRING OPTIONS(description="Method employed: Tier 1 Safe Exact, Tier 2 Alias, Tier 3 Keyword, Tier 4 AI Grounded"),
    resolution_status STRING OPTIONS(description="Status: auto_resolved, dictionary_resolved, ai_grounded, or unresolved"),
    processed_at TIMESTAMP OPTIONS(description="Timestamp when this classification entry was generated in UTC"),
    campaign_id STRING OPTIONS(description="Cross-publisher or cross-platform campaign bundle identifier"),
    package_id STRING OPTIONS(description="Commercial media package bundle identifier")
  >> OPTIONS(description="Array of structured sponsor classification records supporting multi-sponsor placements"),
  source_platform STRING OPTIONS(description="Origin delivery platform (website or telegram)")
)
PARTITION BY DATE(published_at)
CLUSTER BY publisher, review_status;


-- ==============================================================================
-- DATASET: raw_ingestion (Location: asia-southeast1)
-- ==============================================================================

-- 3. Master Raw Telegram Posts Table (15 columns)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_posts` (
  post_id STRING NOT NULL OPTIONS(description="Unique internal post identifier (format: tg_channel_messageId)"),
  channel STRING OPTIONS(description="Native Telegram channel username without @ symbol (e.g., mothershipsg)"),
  post_url STRING OPTIONS(description="Public web URL for message (e.g., https://t.me/mothershipsg/12345)"),
  message_id INT64 OPTIONS(description="Native numeric message identifier within the channel"),
  published_at TIMESTAMP OPTIONS(description="Message publication timestamp in UTC from Telegram MTProto API"),
  text STRING OPTIONS(description="Full raw message text caption including emojis, formatting, and disclosure markers"),
  media_urls ARRAY<STRING> OPTIONS(description="Attached media file links or photo hashes"),
  loaded_at TIMESTAMP NOT NULL OPTIONS(description="Initial pipeline ingestion timestamp in UTC"),
  publisher STRING OPTIONS(description="Canonical news publisher brand (e.g. CNA, Mothership)"),
  destination_urls ARRAY<STRING> OPTIONS(description="Resolved unshortened destination URLs extracted from message links/buttons"),
  is_sponsored BOOLEAN OPTIONS(description="Boolean indicator whether message text matched sponsorship disclosure patterns"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Extracted raw advertiser or sponsor candidate names"),
  sponsorship_evidence STRING OPTIONS(description="Specific disclosure phrase, badge, or tag confirming sponsorship"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when post metadata was last polled or refreshed in UTC"),
  linked_article_ids ARRAY<STRING> OPTIONS(description="Record IDs of website articles linked to or cross-posted in this message")
)
PARTITION BY DATE(published_at)
CLUSTER BY channel, is_sponsored;

-- 4. Timestamped Engagement Metrics Observations Table (12 columns)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_metrics` (
  record_id STRING NOT NULL OPTIONS(description="Unique observation ID (metrics_{channel}_{message_id}_{checkpoint})"),
  post_id STRING OPTIONS(description="Foreign key referencing post_id in raw_ingestion.telegram_posts or branded_content.sponsors"),
  channel STRING NOT NULL OPTIONS(description="Channel username handle without @ symbol"),
  message_id INT64 NOT NULL OPTIONS(description="Native message ID"),
  checkpoint STRING NOT NULL OPTIONS(description="Standard lifecycle checkpoint interval: 1h, 3h, 8h, 24h, or 48h"),
  captured_at TIMESTAMP NOT NULL OPTIONS(description="Actual timestamp when engagement metrics were observed from Telegram API in UTC"),
  post_age_seconds INT64 OPTIONS(description="Actual elapsed post age in seconds at capture time"),
  views INT64 OPTIONS(description="Post view count observed at checkpoint"),
  reactions INT64 OPTIONS(description="Total emoji reaction count observed at checkpoint"),
  forwards INT64 OPTIONS(description="Post forward count observed at checkpoint"),
  status STRING OPTIONS(description="Checkpoint collection status: PENDING, CAPTURED, MISSED, or FAILED"),
  reaction_breakdown ARRAY<STRUCT<
    emoji STRING OPTIONS(description="Unicode emoji symbol or custom reaction document ID"),
    count INT64 OPTIONS(description="Reaction count for this specific emoji")
  >> OPTIONS(description="Structured breakdown of emoji reactions observed on the message")
)
PARTITION BY DATE(captured_at)
CLUSTER BY channel, checkpoint;

-- 5. Unified Operations & Audit Log Table (12 columns)
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.operations_log` (
  event_id STRING NOT NULL OPTIONS(description="Unique event identifier (UUID or run token)"),
  event_type STRING NOT NULL OPTIONS(description="Event category: ingestion_run, sponsor_resolution, entity_update, schema_migration, or system_error"),
  timestamp TIMESTAMP NOT NULL OPTIONS(description="Event execution timestamp in UTC"),
  actor STRING OPTIONS(description="Identity of user, pipeline component, or service account initiating operation"),
  status STRING OPTIONS(description="Execution outcome status: SUCCESS, PARTIAL_SUCCESS, FAILED, or INFO"),
  target_id STRING OPTIONS(description="Primary entity identifier (sponsor_id, record_id, pipeline mode)"),
  affected_record_ids ARRAY<STRING> OPTIONS(description="List of placement record IDs modified by this operation"),
  duration_seconds FLOAT64 OPTIONS(description="Execution duration in seconds for pipeline tasks"),
  workflow_execution_id STRING OPTIONS(description="Cloud Workflows execution ID if invoked via orchestrator"),
  execution_type STRING OPTIONS(description="Execution context: scheduled, manual, or backfill"),
  details_json JSON OPTIONS(description="Structured JSON payload containing operation-specific telemetry and execution context"),
  error_message STRING OPTIONS(description="Detailed error description or traceback for failed operations")
)
PARTITION BY DATE(timestamp)
CLUSTER BY event_type, status;

-- ==============================================================================
-- PHYSICAL TABLES ARCHITECTURE SUMMARY (Strictly 5 Physical Tables in Singapore):
--
-- Dataset: branded_content (asia-southeast1)
-- 1. `dictionary` (6 columns)       — Canonical advertisers, aliases, industries, and corporate brand hierarchies.
-- 2. `sponsors`   (14 columns)      — All sponsored placements, sponsorship evidence, resolved sponsor identities,
--                                     industry classifications, review status, campaign IDs, package IDs,
--                                     and multi-sponsor classifications array.
--
-- Dataset: raw_ingestion (asia-southeast1)
-- 3. `telegram_posts`   (15 columns) — Master raw Telegram posts and ingestion state.
-- 4. `telegram_metrics` (12 columns) — Engagement observations and 5-checkpoint history (1h, 3h, 8h, 24h, 48h).
-- 5. `operations_log`   (12 columns) — Unified operational events, ingestion runs, review actions, and audit trail.
--
-- Note: Total columns across all 5 physical tables: 59 columns.
-- Zero staging tables, zero temporary tables, zero view dependencies.
-- ==============================================================================
