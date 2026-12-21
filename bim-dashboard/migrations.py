"""Idempotent BigQuery schema and data migrations for BIM multiple direct parents & entity metadata."""

from __future__ import annotations

from typing import Any, Dict
from google.cloud import bigquery

DEFAULT_PROJECT_ID = "asiaone-generative-ai"
DEFAULT_DATASET_ID = "branded_content"


def build_v_dashboard_content_sql(
    project_id: str = DEFAULT_PROJECT_ID,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> str:
    """Return the CREATE OR REPLACE VIEW DDL for v_dashboard_content with multi-parent arrays from consolidated 3-table architecture."""
    ds = f"`{project_id}.{dataset_id}"
    return f"""
CREATE OR REPLACE VIEW {ds}.v_dashboard_content` AS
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
  FROM {ds}.dictionary` AS child,
  UNNEST(child.parent_ids) AS pid
  INNER JOIN {ds}.dictionary` AS p
    ON pid = p.sponsor_id
  GROUP BY child.sponsor_id
),
io_deduped AS (
  SELECT *
  FROM {ds}.industry_output`
  QUALIFY ROW_NUMBER() OVER (PARTITION BY record_id ORDER BY processed_at DESC) = 1
)
SELECT
    s.record_id,
    s.source_platform AS source_platform_raw,
    s.meta_details.publisher_platform AS publisher_platform_raw,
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
    s.meta_details.meta_ad_id,
    CASE WHEN s.meta_details.page_name = 'CNA TODAY' THEN 'CNA' ELSE s.meta_details.page_name END AS page_name,
    s.meta_details.page_about,
    s.meta_details.display_format,
    CASE WHEN s.meta_details.is_active = TRUE THEN TRUE ELSE FALSE END AS is_active,
    CASE
        WHEN s.meta_details.is_active = TRUE THEN 'ACTIVE'
        WHEN s.meta_details.meta_ad_id IS NOT NULL OR STARTS_WITH(s.record_id, 'meta_') THEN 'INACTIVE'
        WHEN s.published_end IS NOT NULL THEN 'INACTIVE'
        WHEN s.published_end IS NULL THEN 'UNKNOWN'
        ELSE 'INACTIVE'
    END AS lifecycle_state,
    CASE
        WHEN s.meta_details.is_active = TRUE THEN COALESCE(DATE(s.published_end, 'Asia/Singapore'), DATE(s.meta_details.last_seen_active_at, 'Asia/Singapore'), DATE(s.scraped_at, 'Asia/Singapore'), DATE(s.published_at, 'Asia/Singapore'))
        WHEN s.published_end IS NOT NULL THEN DATE(s.published_end, 'Asia/Singapore')
        WHEN s.meta_details.last_seen_active_at IS NOT NULL THEN DATE(s.meta_details.last_seen_active_at, 'Asia/Singapore')
        ELSE DATE(s.published_at, 'Asia/Singapore')
    END AS effective_end_date,
    CASE
        WHEN s.meta_details.is_active = TRUE THEN GREATEST(1, DATE_DIFF(COALESCE(DATE(s.published_end, 'Asia/Singapore'), DATE(s.meta_details.last_seen_active_at, 'Asia/Singapore'), DATE(s.scraped_at, 'Asia/Singapore'), DATE(s.published_at, 'Asia/Singapore')), DATE(s.published_at, 'Asia/Singapore'), DAY) + 1)
        WHEN s.published_end IS NOT NULL THEN DATE_DIFF(DATE(s.published_end, 'Asia/Singapore'), DATE(s.published_at, 'Asia/Singapore'), DAY) + 1
        WHEN s.meta_details.last_seen_active_at IS NOT NULL THEN GREATEST(1, DATE_DIFF(DATE(s.meta_details.last_seen_active_at, 'Asia/Singapore'), DATE(s.published_at, 'Asia/Singapore'), DAY) + 1)
        ELSE 1
    END AS campaign_duration_days,
    s.meta_details.last_seen_active_at,
    s.meta_details.inactive_detected_at,
    s.meta_details.spend_json,
    s.meta_details.reach_estimate_json,
    s.meta_details.apify_dataset_id,
    s.meta_details.apify_run_id,
    s.meta_details.apify_task_id,
    s.meta_details.apify_actor_id,
    s.meta_details.loaded_at AS meta_loaded_at,
    s.meta_details.source_raw_json,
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
    pl.parents[SAFE_OFFSET(0)].primary_industry AS parent_primary_industry,
    CASE
        WHEN pl.parent_ids IS NOT NULL AND ARRAY_LENGTH(pl.parent_ids) > 0 THEN pl.parent_ids[SAFE_OFFSET(0)]
        ELSE COALESCE(io.resolved_sponsor_id, io.normalized_sponsor, s.record_id)
    END AS reporting_group_id,
    CASE
        WHEN pl.parent_ids IS NOT NULL AND ARRAY_LENGTH(pl.parent_ids) > 0 THEN pl.parent_names[SAFE_OFFSET(0)]
        ELSE COALESCE(NULLIF(TRIM(d.true_name), ''), io.normalized_sponsor, s.record_id)
    END AS reporting_group_name,
    CASE
        WHEN pl.parent_ids IS NOT NULL AND ARRAY_LENGTH(pl.parent_ids) > 0 THEN pl.parent_ids
        ELSE IF(io.resolved_sponsor_id IS NOT NULL, [io.resolved_sponsor_id], CAST([] AS ARRAY<STRING>))
    END AS reporting_group_ids,
    CASE
        WHEN pl.parent_ids IS NOT NULL AND ARRAY_LENGTH(pl.parent_ids) > 0 THEN pl.parent_names
        ELSE IF(COALESCE(NULLIF(TRIM(d.true_name), ''), io.normalized_sponsor) IS NOT NULL, [COALESCE(NULLIF(TRIM(d.true_name), ''), io.normalized_sponsor)], CAST([] AS ARRAY<STRING>))
    END AS reporting_group_names,
    CASE
        WHEN STARTS_WITH(s.record_id, 'facebook_') OR EXISTS (SELECT 1 FROM UNNEST(s.source_platform) sp WHERE LOWER(sp) = 'facebook') THEN 'Facebook'
        WHEN STARTS_WITH(s.record_id, 'instagram_') OR EXISTS (SELECT 1 FROM UNNEST(s.source_platform) sp WHERE LOWER(sp) = 'instagram') THEN 'Instagram'
        WHEN s.meta_details.meta_ad_id IS NOT NULL OR STARTS_WITH(s.record_id, 'meta_') THEN 'Meta'
        WHEN STARTS_WITH(s.record_id, 'telegram_') OR EXISTS (SELECT 1 FROM UNNEST(s.source_platform) sp WHERE LOWER(sp) = 'telegram') THEN 'Telegram'
        ELSE 'Article'
    END AS dashboard_platform,
    COALESCE(
        s.meta_details.meta_ad_id,
        (SELECT r.related_record_id FROM UNNEST(s.related_content) r WHERE r.relationship_type = 'PROMOTES_ARTICLE' LIMIT 1),
        s.record_id
    ) AS package_id
FROM {ds}.sponsors` AS s
LEFT JOIN io_deduped AS io
    ON s.record_id = io.record_id
LEFT JOIN {ds}.dictionary` AS d
    ON io.resolved_sponsor_id = d.sponsor_id
LEFT JOIN parent_lookup AS pl
    ON d.sponsor_id = pl.child_sponsor_id
WHERE s.deleted_at IS NULL;
"""


def apply_migrations(
    client: bigquery.Client,
    project_id: str = DEFAULT_PROJECT_ID,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> Dict[str, Any]:
    """Apply idempotent BigQuery migrations for entity metadata, multi-parent table, audit log, and view."""
    ds = f"`{project_id}.{dataset_id}"

    # 1. Extend dictionary with canonical entity metadata columns
    alter_statements = [
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS entity_type STRING",
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS legal_name STRING",
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS sub_industry STRING",
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS verification_status STRING",
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS supporting_evidence STRING",
        f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP",
    ]
    for stmt in alter_statements:
        client.query(stmt).result()

    # Backfill entity_type and verification_status where NULL
    backfill_dict_sql = f"""
    UPDATE {ds}.dictionary`
    SET
      entity_type = COALESCE(NULLIF(TRIM(entity_type), ''), IF(is_event = TRUE, 'EVENT', 'COMPANY')),
      verification_status = COALESCE(NULLIF(TRIM(verification_status), ''), 'VERIFIED'),
      updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP())
    WHERE entity_type IS NULL OR verification_status IS NULL OR updated_at IS NULL
    """
    client.query(backfill_dict_sql).result()

    # 2. Extend dictionary with parent_ids array column if not present
    client.query(f"ALTER TABLE {ds}.dictionary` ADD COLUMN IF NOT EXISTS parent_ids ARRAY<STRING>").result()

    # 3. Extend sponsors with consolidation columns
    sponsor_alters = [
        f"ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS review_status STRING",
        f"ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP",
        f"ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS deleted_by STRING",
        f"ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS deletion_reason STRING",
        f"""ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS related_content ARRAY<STRUCT<
            related_record_id STRING,
            related_url STRING,
            platform STRING,
            publisher STRING,
            relationship_type STRING,
            discovery_method STRING,
            title STRING,
            discovered_at TIMESTAMP
        >>""",
        f"""ALTER TABLE {ds}.sponsors` ADD COLUMN IF NOT EXISTS meta_details STRUCT<
            meta_ad_id STRING,
            page_name STRING,
            page_about STRING,
            display_format STRING,
            is_active BOOL,
            publisher_platform ARRAY<STRING>,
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
        >""",
    ]
    for stmt in sponsor_alters:
        client.query(stmt).result()

    # 4. Extend industry_output with resolution_status
    client.query(f"ALTER TABLE {ds}.industry_output` ADD COLUMN IF NOT EXISTS resolution_status STRING").result()

    # 5. Update v_dashboard_content view
    client.query(build_v_dashboard_content_sql(project_id, dataset_id)).result()

    # Collect post-migration counts
    counts_sql = f"""
    SELECT
      (SELECT COUNT(*) FROM {ds}.dictionary`) AS dictionary_count,
      (SELECT COUNT(*) FROM {ds}.dictionary` WHERE ARRAY_LENGTH(parent_ids) > 0) AS entities_with_parents_count,
      (SELECT COUNT(*) FROM {ds}.sponsors`) AS sponsors_count,
      (SELECT COUNT(*) FROM {ds}.industry_output`) AS industry_output_count,
      (SELECT COUNT(DISTINCT record_id) FROM {ds}.v_dashboard_content`) AS view_record_count
    """
    row = list(client.query(counts_sql).result())[0]
    return {
        "dictionary_count": row.dictionary_count,
        "entities_with_parents_count": row.entities_with_parents_count,
        "sponsors_count": row.sponsors_count,
        "industry_output_count": row.industry_output_count,
        "view_record_count": row.view_record_count,
    }


def rollback_parent_relationships_to_legacy(
    client: bigquery.Client,
    project_id: str = DEFAULT_PROJECT_ID,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> None:
    """Reversible helper: sync first direct parent from parent_ids back to dictionary.subsumed_under_id."""
    ds = f"`{project_id}.{dataset_id}"
    sql = f"""
    UPDATE {ds}.dictionary` AS d
    SET subsumed_under_id = d.parent_ids[SAFE_OFFSET(0)]
    WHERE ARRAY_LENGTH(d.parent_ids) > 0
    """
    client.query(sql).result()


if __name__ == "__main__":
    from bigquery_client import BigQueryDataService

    svc = BigQueryDataService()
    res = apply_migrations(svc.client, DEFAULT_PROJECT_ID, DEFAULT_DATASET_ID)
    print("Migration applied:", res)
