-- ==============================================================================
-- BIM V3.0 BigQuery Production Schema Definitions (Consolidated 5 Physical Tables)
-- Datasets:
--   - asiaone-generative-ai.raw_ingestion (Location: US)
--   - asiaone-generative-ai.branded_content (Location: asia-southeast1)
--
-- Authoritative architecture: Exactly 5 permanent physical tables.
-- Zero staging tables, zero temporary tables, zero materialized views.
-- ==============================================================================

-- Table: asiaone-generative-ai.raw_ingestion.telegram_posts
-- Description: Immutable raw ingestion log for native Telegram messages collected via MTProto API.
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
  media_urls ARRAY<STRING> OPTIONS(description="Array of attached media URLs, photo hashes, or document links"),
  loaded_at TIMESTAMP NOT NULL OPTIONS(description="Initial pipeline ingestion timestamp UTC"),
  channel_id STRING OPTIONS(description="Telegram native channel integer ID as string"),
  publisher STRING OPTIONS(description="Canonical publisher name mapped from channel username"),
  destination_urls ARRAY<STRING> OPTIONS(description="Resolved unshortened destination URLs extracted from message links or inline buttons"),
  is_sponsored BOOLEAN OPTIONS(description="Boolean indicator whether message text matched sponsorship disclosure patterns"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Extracted raw advertiser or sponsor candidate names"),
  sponsorship_evidence STRING OPTIONS(description="Specific disclosure phrase, badge, or tag confirming sponsorship"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when post metadata was last polled or refreshed"),
  linked_article_ids ARRAY<STRING> OPTIONS(description="Array of foreign key record_ids referencing matching Website placements in branded_content.sponsors")
)
PARTITION BY DATE(published_at)
CLUSTER BY channel, is_sponsored;

-- Table: asiaone-generative-ai.raw_ingestion.telegram_metrics
-- Description: Time-series performance checkpoints (1h, 3h, 8h, 24h, 48h) for tracked Telegram sponsored messages.
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.telegram_metrics` (
  record_id STRING NOT NULL OPTIONS(description="Foreign key to branded_content.sponsors.record_id"),
  channel STRING NOT NULL OPTIONS(description="Telegram channel username"),
  message_id INT64 NOT NULL OPTIONS(description="Native integer message ID"),
  checkpoint STRING NOT NULL OPTIONS(description="Standard lifecycle checkpoint interval: 1h, 3h, 8h, 24h, or 48h"),
  captured_at TIMESTAMP NOT NULL OPTIONS(description="Actual timestamp when engagement metrics were observed from Telegram API"),
  post_age_seconds INT64 OPTIONS(description="Actual elapsed post age in seconds at capture time"),
  views INT64 OPTIONS(description="Post view count observed at checkpoint"),
  reactions INT64 OPTIONS(description="Total emoji reaction count observed at checkpoint"),
  forwards INT64 OPTIONS(description="Post forward count observed at checkpoint"),
  status STRING OPTIONS(description="Checkpoint collection status: PENDING, CAPTURED, MISSED, or FAILED"),
  reaction_breakdown ARRAY<STRUCT<
    emoji STRING OPTIONS(description="UTF-8 emoji character or Telegram custom emoji representation observed on the post"),
    count INT64 OPTIONS(description="Number of reactions recorded for this specific emoji at this checkpoint")
  >> OPTIONS(description="Explicit structured breakdown of individual emoji reactions observed at checkpoint")
)
PARTITION BY DATE(captured_at)
CLUSTER BY channel, checkpoint;

-- Table: asiaone-generative-ai.raw_ingestion.operations_log
-- Description: Unified operational, audit, and pipeline execution log for all BIM ingestion and review events.
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.raw_ingestion.operations_log` (
  event_id STRING NOT NULL OPTIONS(description="Unique UUID or hash identifying this operational, pipeline, or audit event"),
  event_type STRING NOT NULL OPTIONS(description="Event category: ingestion_run, sponsor_resolution, entity_update, schema_migration, or system_error"),
  timestamp TIMESTAMP NOT NULL OPTIONS(description="Event execution timestamp in UTC"),
  actor STRING OPTIONS(description="System service, scheduler, pipeline worker, or human analyst initiating the event"),
  status STRING OPTIONS(description="Execution outcome status: SUCCESS, PARTIAL_SUCCESS, FAILED, or INFO"),
  target_id STRING OPTIONS(description="Identifier of the primary entity, pipeline run, or table targeted by this operation"),
  affected_record_ids ARRAY<STRING> OPTIONS(description="List of record_id keys in sponsors or dictionary modified by this operation"),
  duration_seconds FLOAT64 OPTIONS(description="Total execution duration in seconds for this operational task or pipeline phase"),
  workflow_execution_id STRING OPTIONS(description="Cloud Workflows, Cloud Run Job, or Cloud Scheduler execution identifier"),
  execution_type STRING OPTIONS(description="Execution mode or trigger mechanism: SCHEDULED, MANUAL_RETRY, BACKFILL, or AUDIT"),
  details_json JSON OPTIONS(description="Structured JSON payload capturing operation-specific metrics, counts, and parameters"),
  error_message STRING OPTIONS(description="Detailed error description or traceback for failed operations")
)
PARTITION BY DATE(timestamp)
CLUSTER BY event_type, status;

-- Table: asiaone-generative-ai.branded_content.sponsors
-- Description: Authoritative repository for sponsored and branded content placements across Singapore publishers.
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.sponsors` (
  record_id STRING NOT NULL OPTIONS(description="Authoritative unique placement identifier (format: prefix_hash)"),
  source_platform ARRAY<STRING> OPTIONS(description="Array of origin delivery platforms (e.g., website, telegram, facebook, instagram)"),
  content_type STRING OPTIONS(description="Content presentation format (e.g., article, video, image, post, carousel)"),
  publisher STRING OPTIONS(description="Canonical publisher name (one of 9 monitored Singapore news outlets)"),
  content_url STRING OPTIONS(description="Canonical public URL of the published sponsored placement"),
  title STRING OPTIONS(description="Headline or primary title of the sponsored article or post"),
  content_text STRING OPTIONS(description="Extracted article body text, post caption, or message transcript"),
  published_at TIMESTAMP OPTIONS(description="Original publication timestamp in UTC"),
  sponsors_raw ARRAY<STRING> OPTIONS(description="Array of raw sponsor names, tags, or disclosure mentions extracted from source"),
  media_urls ARRAY<STRING> OPTIONS(description="Array of media asset URLs (images, videos, cover art) associated with placement"),
  scraped_at TIMESTAMP OPTIONS(description="Timestamp when the placement was initially ingested by crawler"),
  review_status STRING OPTIONS(description="HITL analyst review workflow status: pending, in_review, or completed"),
  deleted_at TIMESTAMP OPTIONS(description="Timestamp of soft-deletion; NULL for active placements"),
  native_post_id STRING OPTIONS(description="Platform-native item identifier (Telegram message ID or Meta Ad ID)"),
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

-- Table: asiaone-generative-ai.branded_content.dictionary
-- Description: Authoritative brand and sponsor registry maintaining canonical entity names, taxonomy mapping, and brand hierarchies.
CREATE TABLE IF NOT EXISTS `asiaone-generative-ai.branded_content.dictionary` (
  sponsor_id STRING NOT NULL OPTIONS(description="Authoritative unique entity identifier (format: SP0001, SP0002...)"),
  true_name STRING NOT NULL OPTIONS(description="Canonical display name of the sponsor with proper capitalization and branding"),
  aliases ARRAY<STRING> OPTIONS(description="Array of alternate brand names, colloquial spellings, and historical aliases"),
  primary_industry STRING OPTIONS(description="Authoritative primary industry (strictly one of 22 BIM canonical industries)"),
  updated_at TIMESTAMP OPTIONS(description="Timestamp when entity record was last modified"),
  parent_sponsor_id STRING OPTIONS(description="Direct parent sponsor ID for corporate ownership and group hierarchy rollup")
)
CLUSTER BY sponsor_id, primary_industry;

-- ==============================================================================
-- PHYSICAL TABLES ARCHITECTURE SUMMARY (Strictly 5 Physical Tables):
--
-- Dataset: branded_content (asia-southeast1)
-- 1. `sponsors` (27 columns) — Authoritative repository for all sponsored and branded content placements.
-- 2. `dictionary` (6 columns) — Authoritative brand and sponsor registry maintaining canonical entity names and taxonomy.
--
-- Dataset: raw_ingestion (US)
-- 3. `telegram_posts` (19 columns) — Immutable raw ingestion log for native Telegram messages collected via MTProto API.
-- 4. `telegram_metrics` (11 columns) — Time-series performance checkpoints (1h, 3h, 8h, 24h, 48h) for tracked Telegram messages.
-- 5. `operations_log` (12 columns) — Unified operational, audit, and pipeline execution log for all BIM ingestion and review events.
--
-- Total columns across 5 physical tables: 75 columns. Zero legacy views, zero staging tables.
-- ==============================================================================
