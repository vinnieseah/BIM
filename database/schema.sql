-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions (Consolidated 5 Physical Tables)
-- Datasets:
--   - asiaone-generative-ai.raw_ingestion (Location: US)
--   - asiaone-generative-ai.branded_content (Location: asia-southeast1)
--
-- Authoritative architecture: Exactly 5 permanent physical tables.
-- Zero staging tables, zero temporary tables, zero materialized views.
-- ==============================================================================

-- ==============================================================================
-- DATASET: raw_ingestion (Location: US)
-- ==============================================================================

-- 1. Master Raw Telegram Posts Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_posts` (
  post_id STRING NOT NULL OPTIONS(description="Unique internal post identifier (format: tg_channel_messageId)"),
  channel STRING OPTIONS(description="Native Telegram channel username without @ symbol (e.g., mothershipsg)"),
  post_url STRING OPTIONS(description="Public web URL for message (e.g., https://t.me/mothershipsg/12345)"),
  message_id INT64 OPTIONS(description="Native numeric message identifier within the channel"),
  published_at TIMESTAMP OPTIONS(description="Message publication timestamp in UTC from Telegram MTProto API"),
  text STRING OPTIONS(description="Full raw message text caption including emojis, formatting, and disclosure markers"),
  views INT64 OPTIONS(description="Raw view count captured at message ingestion time"),
  forwards INT64 OPTIONS(description="Raw forward and share count captured at ingestion time"),
  reactions_count INT64 OPTIONS(description="Total aggregated reaction count at ingestion time"),
  media_urls ARRAY<STRING> OPTIONS(description="Attached media file links or photo hashes"),
  raw_data JSON OPTIONS(description="Complete unmodified Telegram API MTProto JSON payload for forensic replay"),
  apify_task_id STRING OPTIONS(description="Legacy ingestion task identifier if applicable"),
  apify_run_id STRING OPTIONS(description="Legacy ingestion run identifier if applicable"),
  apify_dataset_id STRING OPTIONS(description="Legacy ingestion dataset identifier if applicable"),
  loaded_at TIMESTAMP NOT NULL OPTIONS(description="Initial pipeline ingestion timestamp UTC"),
  channel_id STRING OPTIONS(description="Telegram native channel integer ID as string"),
  publisher STRING OPTIONS(description="Canonical news publisher brand (e.g. CNA, Mothership)"),
  destination_urls ARRAY<STRING> OPTIONS(description="Resolved unshortened destination URLs extracted from message links/buttons"),
  is_sponsored BOOLEAN OPTIONS(description="Boolean indicator whether message text matched sponsorship disclosure patterns"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Extracted raw advertiser or sponsor candidate names"),
  sponsorship_evidence STRING OPTIONS(description="Specific disclosure phrase, badge, or tag confirming sponsorship"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when post metadata was last polled or refreshed")
)
PARTITION BY DATE(published_at)
CLUSTER BY channel, is_sponsored;

-- 2. Timestamped Engagement Metrics Observations Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_metrics` (
  record_id STRING NOT NULL OPTIONS(description="Unique observation ID (metrics_{channel}_{message_id}_{checkpoint})"),
  native_post_id STRING OPTIONS(description="Foreign key referencing native_post_id in branded_content.sponsors"),
  channel STRING NOT NULL OPTIONS(description="Channel username handle"),
  message_id INT64 NOT NULL OPTIONS(description="Native message ID"),
  checkpoint STRING NOT NULL OPTIONS(description="Standard lifecycle checkpoint interval: 1h, 3h, 8h, 24h, or 48h"),
  captured_at TIMESTAMP NOT NULL OPTIONS(description="Actual timestamp when engagement metrics were observed from Telegram API"),
  post_age_seconds INT64 OPTIONS(description="Actual elapsed post age in seconds at capture time"),
  views INT64 OPTIONS(description="Post view count observed at checkpoint"),
  reactions INT64 OPTIONS(description="Total emoji reaction count observed at checkpoint"),
  forwards INT64 OPTIONS(description="Post forward count observed at checkpoint"),
  comments INT64 OPTIONS(description="Comment count observed at checkpoint (if available)"),
  status STRING OPTIONS(description="Checkpoint collection status: PENDING, CAPTURED, MISSED, or FAILED")
)
PARTITION BY DATE(captured_at)
CLUSTER BY channel, checkpoint;

-- 3. Unified Operations & Audit Log Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.operations_log` (
  event_id STRING NOT NULL OPTIONS(description="Unique event identifier (UUID or run token)"),
  event_type STRING NOT NULL OPTIONS(description="Event category: ingestion_run, sponsor_resolution, entity_update, schema_migration, or system_error"),
  timestamp TIMESTAMP NOT NULL OPTIONS(description="Event execution timestamp in UTC"),
  actor STRING OPTIONS(description="Identity of user or service account initiating operation"),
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
-- DATASET: branded_content (Location: asia-southeast1)
-- ==============================================================================

-- 4. Master Unified Sponsored Placements & Classifications Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Authoritative unique placement identifier (format: prefix_hash)"),
  source_platform ARRAY<STRING> OPTIONS(description="Array of origin delivery platforms (e.g., website, telegram, facebook, instagram)"),
  content_type STRING OPTIONS(description="Content presentation format (e.g., article, video, image, post, carousel)"),
  publisher STRING OPTIONS(description="Canonical publisher name (one of 9 monitored Singapore news outlets)"),
  content_url STRING OPTIONS(description="Canonical public URL of the published sponsored placement"),
  title STRING OPTIONS(description="Headline or primary title of the sponsored article or post"),
  content_text STRING OPTIONS(description="Extracted article body text, post caption, or message transcript"),
  published_at TIMESTAMP OPTIONS(description="Original publication timestamp in UTC"),
  published_end TIMESTAMP OPTIONS(description="End timestamp for multi-day placements or campaigns (if applicable)"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Array of raw sponsor names, tags, or disclosure mentions extracted from source"),
  media_urls ARRAY<STRING> OPTIONS(description="Array of media asset URLs (images, videos, cover art) associated with placement"),
  scraped_at TIMESTAMP OPTIONS(description="Timestamp when the placement was initially ingested by crawler"),
  review_status STRING OPTIONS(description="HITL analyst review workflow status: pending, in_review, or completed"),
  deleted_at TIMESTAMP OPTIONS(description="Timestamp of soft-deletion; NULL for active placements"),
  deleted_by STRING OPTIONS(description="User identity or service account that executed soft-deletion"),
  deletion_reason STRING OPTIONS(description="Audit explanation or business rationale for soft-deletion"),
  meta_details STRUCT<
    meta_ad_id STRING OPTIONS(description="Legacy Meta Ad Library identifier"),
    page_name STRING OPTIONS(description="Legacy Facebook page display name"),
    page_about STRING OPTIONS(description="Legacy Facebook page description"),
    display_format STRING OPTIONS(description="Legacy creative display format"),
    is_active BOOLEAN OPTIONS(description="Legacy ad active flag at collection time"),
    publisher_platform ARRAY<STRING> OPTIONS(description="Array of Meta platforms where ad ran"),
    spend_json STRING OPTIONS(description="Legacy spend JSON"),
    reach_estimate_json STRING OPTIONS(description="Legacy reach estimate JSON"),
    apify_dataset_id STRING OPTIONS(description="Apify dataset identifier"),
    apify_run_id STRING OPTIONS(description="Apify run identifier"),
    apify_task_id STRING OPTIONS(description="Apify task identifier"),
    apify_actor_id STRING OPTIONS(description="Apify actor identifier"),
    loaded_at TIMESTAMP OPTIONS(description="Legacy ingestion timestamp"),
    source_raw_json STRING OPTIONS(description="Legacy raw JSON payload"),
    last_seen_active_at TIMESTAMP OPTIONS(description="Last seen active timestamp"),
    inactive_detected_at TIMESTAMP OPTIONS(description="Inactive detected timestamp")
  > OPTIONS(description="Legacy Meta Ad Library metadata container (retained for historical reference; isolated from active analytics)"),
  related_content ARRAY<STRUCT<
    related_record_id STRING OPTIONS(description="Identifier of linked related placement"),
    related_url STRING OPTIONS(description="URL of linked related placement"),
    platform STRING OPTIONS(description="Platform of linked related placement"),
    publisher STRING OPTIONS(description="Publisher of linked related placement"),
    relationship_type STRING OPTIONS(description="Link relationship type (e.g., CROSS_POST, PACKAGE_COMPONENT)"),
    discovery_method STRING OPTIONS(description="Method used to associate related placements"),
    title STRING OPTIONS(description="Title of linked related placement"),
    discovered_at TIMESTAMP OPTIONS(description="Timestamp when relationship was discovered")
  >> OPTIONS(description="Array of cross-platform placements belonging to the same commercial package"),
  native_post_id STRING OPTIONS(description="Platform-native item identifier (Telegram message ID or Meta Ad ID)"),
  native_url STRING OPTIONS(description="Platform-native direct URL (e.g., t.me/channel/message_id)"),
  author_id STRING OPTIONS(description="Channel ID, page ID, or author account identifier from source platform"),
  author_name STRING OPTIONS(description="Display name of publishing channel or author account"),
  sponsorship_evidence STRING OPTIONS(description="Specific disclosure phrase, badge, or tag confirming sponsorship"),
  disclosure_type STRING OPTIONS(description="Mechanism of sponsorship disclosure: category_tag, byline_text, hashtag, or visual_badge"),
  campaign_id STRING OPTIONS(description="Consolidated cross-publisher campaign identifier"),
  package_id STRING OPTIONS(description="Multi-format or multi-channel commercial package bundle identifier"),
  resolved_sponsor_id STRING OPTIONS(description="Primary resolved dictionary sponsor ID (SPxxxx); NULL if unmapped or multi-sponsor"),
  normalized_sponsor STRING OPTIONS(description="Primary canonical brand or sponsor name after entity resolution"),
  final_industry STRING OPTIONS(description="Primary canonical industry assigned to placement (one of 22 BIM industries)"),
  confidence_score FLOAT64 OPTIONS(description="Primary classification confidence score (0.0 to 1.0)"),
  review_flag STRING OPTIONS(description="Review triage classification: Done, Needs Review, or auto_passed"),
  method STRING OPTIONS(description="Classification tier or resolution method: Tier 1 Exact, Tier 2 Alias, Tier 3 Keyword, Tier 4 AI"),
  resolution_status STRING OPTIONS(description="Entity resolution outcome: auto_resolved, dictionary_resolved, ai_grounded, or unresolved"),
  classified_at TIMESTAMP OPTIONS(description="Timestamp when primary classification was executed"),
  classifications ARRAY<STRUCT<
    output_id STRING OPTIONS(description="Unique identifier for this classification instance"),
    resolved_sponsor_id STRING OPTIONS(description="Dictionary sponsor ID (SPxxxx) if mapped to registered entity"),
    normalized_sponsor STRING OPTIONS(description="Canonical sponsor brand name for this classification"),
    final_industry STRING OPTIONS(description="Assigned canonical industry (one of 22 BIM taxonomy categories)"),
    confidence_score FLOAT64 OPTIONS(description="Classification confidence score (0.0 to 1.0)"),
    review_flag STRING OPTIONS(description="Review triage flag for this classification instance"),
    method STRING OPTIONS(description="Method employed: Tier 1 Safe Exact, Tier 2 Alias, Tier 3 Keyword, Tier 4 AI Grounded"),
    resolution_status STRING OPTIONS(description="Status: auto_resolved, dictionary_resolved, ai_grounded, or unresolved"),
    processed_at TIMESTAMP OPTIONS(description="Timestamp when this classification entry was generated")
  >> OPTIONS(description="Array of structured sponsor classification records supporting multi-sponsor placements")
)
PARTITION BY DATE(published_at)
CLUSTER BY publisher, review_status;

-- 5. Authoritative Advertiser Dictionary Table
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Authoritative unique entity identifier (format: SP0001, SP0002...)"),
  true_name STRING NOT NULL OPTIONS(description="Canonical display name of the sponsor with proper capitalization and branding"),
  aliases ARRAY<STRING> OPTIONS(description="Array of alternate brand names, colloquial spellings, and historical aliases"),
  primary_industry STRING OPTIONS(description="Authoritative primary industry (strictly one of 22 BIM canonical industries)"),
  combined_name_pool ARRAY<STRING> OPTIONS(description="Combined search and candidate tokens for fast matching"),
  subsumed_under_id STRING OPTIONS(description="Primary parent sponsor ID for direct child-to-parent hierarchy rollup"),
  is_event BOOLEAN OPTIONS(description="Boolean flag indicating whether entity is an event rather than an operating company"),
  entity_type STRING OPTIONS(description="Entity category: COMPANY, BRAND, EVENT, GOVERNMENT_AGENCY, EDUCATIONAL_INSTITUTION, PROPERTY, PRODUCT, ORGANISATION"),
  legal_name STRING OPTIONS(description="Full registered corporate legal name (e.g., DBS Bank Ltd, Grab Holdings Inc)"),
  sub_industry STRING OPTIONS(description="Granular business vertical, domain specialization, or sector descriptor"),
  verification_status STRING OPTIONS(description="Analyst review verification status: VERIFIED, PROVISIONAL, or UNVERIFIED"),
  supporting_evidence STRING OPTIONS(description="Research notes or official registration links justifying entity entry"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when entity record was last modified"),
  parent_ids ARRAY<STRING> OPTIONS(description="Array of parent sponsor IDs representing corporate ownership or group hierarchy")
)
CLUSTER BY sponsor_id, primary_industry;

-- ==============================================================================
-- PHYSICAL TABLES ARCHITECTURE SUMMARY (Strictly 5 Physical Tables):
--
-- Dataset: branded_content (asia-southeast1)
-- 1. `sponsors` (35 columns) — All sponsored placements, sponsorship evidence, resolved sponsor identities,
--                 industry classifications, review status, campaign IDs, package IDs,
--                 and multi-sponsor classifications array.
-- 2. `dictionary` (14 columns) — Canonical advertisers, aliases, industries, and corporate brand hierarchies.
--
-- Dataset: raw_ingestion (US)
-- 3. `telegram_posts` (22 columns) — Master raw Telegram posts and ingestion state.
-- 4. `telegram_metrics` (12 columns) — Engagement observations and 5-checkpoint history (1h, 3h, 8h, 24h, 48h).
-- 5. `operations_log` (12 columns) — Unified operational events, ingestion runs, review actions, and audit trail.
--
-- Note: Views, materialized views, duplicate staging tables, and separate classification/audit
-- tables have been completely eliminated. Total columns across 5 tables: 95 columns.
-- ==============================================================================
