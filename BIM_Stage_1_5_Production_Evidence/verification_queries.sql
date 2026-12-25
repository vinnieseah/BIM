-- ==============================================================================
-- BIM STAGES 1–5 PRODUCTION VERIFICATION QUERIES
-- Project: asiaone-generative-ai | Location: asia-southeast1 (Singapore)
-- Tables:
--   1. branded_content.sponsors
--   2. branded_content.dictionary
--   3. raw_ingestion.telegram_posts
--   4. raw_ingestion.telegram_metrics
--   5. raw_ingestion.operations_log
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- 1. TABLE ROW COUNTS AND STORAGE INTEGRITY
-- ------------------------------------------------------------------------------
SELECT 'branded_content.sponsors' AS table_name, COUNT(*) AS row_count, COUNT(DISTINCT record_id) AS unique_keys
FROM `asiaone-generative-ai.branded_content.sponsors`
UNION ALL
SELECT 'branded_content.dictionary', COUNT(*), COUNT(DISTINCT sponsor_id)
FROM `asiaone-generative-ai.branded_content.dictionary`
UNION ALL
SELECT 'raw_ingestion.telegram_posts', COUNT(*), COUNT(DISTINCT post_id)
FROM `asiaone-generative-ai.raw_ingestion.telegram_posts`
UNION ALL
SELECT 'raw_ingestion.telegram_metrics', COUNT(*), COUNT(DISTINCT record_id)
FROM `asiaone-generative-ai.raw_ingestion.telegram_metrics`
UNION ALL
SELECT 'raw_ingestion.operations_log', COUNT(*), COUNT(DISTINCT event_id)
FROM `asiaone-generative-ai.raw_ingestion.operations_log`;

-- ------------------------------------------------------------------------------
-- 2. PUBLISHER & PLATFORM COVERAGE IN SPONSORS
-- ------------------------------------------------------------------------------
SELECT 
  publisher,
  source_platform,
  COUNT(*) AS placement_count,
  MIN(published_at) AS earliest_placement,
  MAX(published_at) AS latest_placement
FROM `asiaone-generative-ai.branded_content.sponsors`
WHERE deleted_at IS NULL
GROUP BY publisher, source_platform
ORDER BY publisher, source_platform;

-- ------------------------------------------------------------------------------
-- 3. MULTI-SPONSOR PLACEMENTS VERIFICATION
-- ------------------------------------------------------------------------------
SELECT 
  record_id,
  publisher,
  source_platform,
  title,
  ARRAY_LENGTH(classifications) AS sponsor_count,
  ARRAY(SELECT AS STRUCT normalized_sponsor, resolved_sponsor_id, final_industry, confidence_score, method FROM UNNEST(classifications)) AS sponsors
FROM `asiaone-generative-ai.branded_content.sponsors`
WHERE ARRAY_LENGTH(classifications) > 1 AND deleted_at IS NULL
ORDER BY published_at DESC
LIMIT 10;

-- ------------------------------------------------------------------------------
-- 4. SPONSOR MATCHING METHOD BREAKDOWN
-- ------------------------------------------------------------------------------
SELECT 
  c.method AS matching_method,
  COUNT(*) AS count,
  ROUND(AVG(c.confidence_score), 2) AS avg_confidence,
  COUNT(DISTINCT c.resolved_sponsor_id) AS distinct_sponsors_resolved
FROM `asiaone-generative-ai.branded_content.sponsors` s,
UNNEST(s.classifications) c
WHERE s.deleted_at IS NULL
GROUP BY c.method
ORDER BY count DESC;

-- ------------------------------------------------------------------------------
-- 5. TELEGRAM METRICS PERFORMANCE CHECKPOINTS
-- ------------------------------------------------------------------------------
SELECT 
  checkpoint,
  COUNT(*) AS total_observations,
  ROUND(AVG(views), 1) AS avg_views,
  MAX(views) AS max_views,
  ROUND(AVG(reactions), 1) AS avg_reactions,
  ROUND(AVG(forwards), 1) AS avg_forwards,
  ROUND(AVG(post_age_seconds), 0) AS avg_post_age_seconds
FROM `asiaone-generative-ai.raw_ingestion.telegram_metrics`
WHERE status = 'captured'
GROUP BY checkpoint
ORDER BY 
  CASE checkpoint 
    WHEN '1h' THEN 1
    WHEN '3h' THEN 2
    WHEN '8h' THEN 3
    WHEN '24h' THEN 4
    WHEN '48h' THEN 5
    ELSE 6
  END;

-- ------------------------------------------------------------------------------
-- 6. RECENT TELEGRAM PERFORMANCE CHECKPOINTS CAPTURED
-- ------------------------------------------------------------------------------
SELECT 
  record_id,
  post_id,
  channel,
  checkpoint,
  captured_at,
  post_age_seconds,
  views,
  reactions,
  forwards
FROM `asiaone-generative-ai.raw_ingestion.telegram_metrics`
ORDER BY captured_at DESC
LIMIT 15;

-- ------------------------------------------------------------------------------
-- 7. RECENT AUDIT AND OPERATIONS LOG
-- ------------------------------------------------------------------------------
SELECT 
  event_id,
  event_type,
  actor,
  status,
  target_id,
  timestamp,
  duration_seconds
FROM `asiaone-generative-ai.raw_ingestion.operations_log`
ORDER BY timestamp DESC
LIMIT 20;

-- ------------------------------------------------------------------------------
-- 8. HUMAN REVIEW DECISION PROTECTION INVARIANT CHECK
-- Must return 0 rows with invalid review status or null classifications
-- ------------------------------------------------------------------------------
SELECT 
  record_id,
  publisher,
  review_status,
  title
FROM `asiaone-generative-ai.branded_content.sponsors`
WHERE review_status IS NOT NULL 
  AND UPPER(review_status) NOT IN ('PENDING', 'COMPLETED', 'APPROVED', 'REJECTED');

-- ------------------------------------------------------------------------------
-- 9. DICTIONARY HIERARCHY SELF-REFERENCE AUDIT
-- Must return 0 rows
-- ------------------------------------------------------------------------------
SELECT 
  sponsor_id,
  true_name,
  parent_sponsor_id
FROM `asiaone-generative-ai.branded_content.dictionary`
WHERE sponsor_id = parent_sponsor_id;


-- ------------------------------------------------------------------------------
-- 10. STRICT 72-HOUR MAXIMUM COMMERCIAL PACKAGE SPAN AUDIT
-- Must return 0 rows (all commercial packages must span <= 72.0 hours)
-- ------------------------------------------------------------------------------
SELECT 
  c.package_id,
  c.campaign_id,
  s.publisher,
  ANY_VALUE(c.normalized_sponsor) AS sponsor,
  MIN(s.published_at) AS package_start,
  MAX(s.published_at) AS package_end,
  ROUND(TIMESTAMP_DIFF(MAX(s.published_at), MIN(s.published_at), SECOND) / 3600.0, 2) AS span_hours,
  COUNT(DISTINCT s.record_id) AS placement_count
FROM `asiaone-generative-ai.branded_content.sponsors` s,
UNNEST(s.classifications) c
WHERE c.package_id IS NOT NULL AND s.deleted_at IS NULL
GROUP BY c.package_id, c.campaign_id, s.publisher
HAVING span_hours > 72.0;

-- ------------------------------------------------------------------------------
-- 11. TELEGRAM SPONSORSHIP FLAG AUDIT
-- Must return 0 NULLs; exactly 375 TRUE and 29,157 FALSE across 29,532 posts
-- ------------------------------------------------------------------------------
SELECT 
  is_sponsored,
  COUNT(*) AS post_count
FROM `asiaone-generative-ai.raw_ingestion.telegram_posts`
GROUP BY is_sponsored;

-- ------------------------------------------------------------------------------
-- 12. RESOLUTION STATUS AUDIT ON ACTIVE PLACEMENTS
-- Must return 0 rows with NULL or 'Unresolved'
-- ------------------------------------------------------------------------------
SELECT 
  c.resolution_status,
  COUNT(*) AS classification_count
FROM `asiaone-generative-ai.branded_content.sponsors` s,
UNNEST(s.classifications) c
WHERE s.deleted_at IS NULL
GROUP BY c.resolution_status;

-- ------------------------------------------------------------------------------
-- 13. WEBSITE-TELEGRAM LINKING AUDIT
-- Must return exactly 31 linked Telegram posts
-- ------------------------------------------------------------------------------
SELECT 
  post_id,
  channel,
  published_at,
  linked_article_ids
FROM `asiaone-generative-ai.raw_ingestion.telegram_posts`
WHERE ARRAY_LENGTH(linked_article_ids) > 0;
