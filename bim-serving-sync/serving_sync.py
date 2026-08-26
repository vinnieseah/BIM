"""
BIM Serving Sync & Verification Job
Validates serving view integrity, runs consistency audits, and generates sync health reports.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

from google.cloud import bigquery
import google.auth

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bim_serving_sync")


def get_bq_client(project_id: str) -> bigquery.Client:
    try:
        import subprocess
        from google.oauth2.credentials import Credentials
        token = subprocess.check_output(["gcloud.cmd", "auth", "print-access-token"], text=True).strip()
        if token:
            return bigquery.Client(project=project_id, credentials=Credentials(token))
    except Exception:
        pass
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return bigquery.Client(project=project_id, credentials=creds)


def refresh_physical_serving_tables(
    client: bigquery.Client,
    project_id: str,
    dataset: str,
    serving_view: str = "v_dashboard_content",
) -> dict:
    """
    Executes full physical serving table synchronization:
    1. Materializes branded_content.dashboard_content from v_dashboard_content excluding deleted_records.
    2. Materializes branded_content.dashboard_content_explorer (collapsed record level).
    3. Materializes branded_content.dashboard_analysis_daily (precomputed daily aggregates).
    4. Materializes branded_content.dashboard_review_weekly (weekly HITL review aggregates).
    """
    logger.info("=" * 60)
    logger.info("Starting Physical Serving Tables Refresh for %s.%s", project_id, dataset)
    logger.info("=" * 60)

    sync_results = {}

    # Step 1: Materialize dashboard_content
    t0 = time.perf_counter()
    dc_trunc = f"TRUNCATE TABLE `{project_id}.{dataset}.dashboard_content`"
    dc_ins = f"""
        INSERT INTO `{project_id}.{dataset}.dashboard_content`
        (
          record_id,
          dashboard_platform,
          content_type,
          publisher,
          content_url,
          title,
          content_text,
          published_at,
          published_date,
          published_datetime_sgt,
          published_end,
          sponsors_raw,
          media_urls,
          media_count,
          scraped_at,
          meta_ad_id,
          page_name,
          page_about,
          display_format,
          is_active,
          lifecycle_state,
          effective_end_date,
          campaign_duration_days,
          last_seen_active_at,
          inactive_detected_at,
          spend_json,
          reach_estimate_json,
          apify_run_id,
          loaded_at,
          resolved_sponsor_id,
          normalized_sponsor,
          final_industry,
          confidence_score,
          review_flag,
          classification_method,
          processed_at,
          content_date,
          week_start,
          month_start,
          canonical_sponsor,
          canonical_industry,
          package_id
        )
        SELECT
          v.record_id,
          v.dashboard_platform,
          v.content_type,
          v.publisher,
          v.content_url,
          v.title,
          v.content_text,
          v.published_at,
          v.published_date,
          v.published_datetime_sgt,
          v.published_end,
          v.sponsors_raw,
          v.media_urls,
          v.media_count,
          v.scraped_at,
          v.meta_ad_id,
          v.page_name,
          v.page_about,
          v.display_format,
          v.is_active,
          v.lifecycle_state,
          v.effective_end_date,
          v.campaign_duration_days,
          v.last_seen_active_at,
          v.inactive_detected_at,
          v.spend_json,
          v.reach_estimate_json,
          v.apify_run_id,
          v.loaded_at,
          v.resolved_sponsor_id,
          v.normalized_sponsor,
          v.final_industry,
          v.confidence_score,
          v.review_flag,
          v.classification_method,
          v.processed_at,
          v.content_date,
          v.week_start,
          v.month_start,
          v.canonical_sponsor,
          v.canonical_industry,
          v.package_id
        FROM `{project_id}.{dataset}.{serving_view}` v
        WHERE NOT EXISTS (
          SELECT 1 FROM `{project_id}.{dataset}.deleted_records` d
          WHERE d.record_id = v.record_id
        )
    """
    logger.info("Stage 1: Materializing `%s.%s.dashboard_content` from `%s` ...", project_id, dataset, serving_view)
    client.query(dc_trunc).result()
    client.query(dc_ins).result()
    dc_elapsed = round(time.perf_counter() - t0, 3)
    sync_results["dashboard_content"] = {"status": "SUCCESS", "elapsed_sec": dc_elapsed}
    logger.info("Stage 1 Complete: `dashboard_content` materialized in %.3fs", dc_elapsed)

    # Step 2: Materialize dashboard_content_explorer
    t0 = time.perf_counter()
    dce_trunc = f"TRUNCATE TABLE `{project_id}.{dataset}.dashboard_content_explorer`"
    dce_ins = f"""
        INSERT INTO `{project_id}.{dataset}.dashboard_content_explorer`
        (
          record_id, publisher, published_at, published_date, content_type, content_url,
          title, content_text, platforms, sponsors, industries, media_urls, meta_ad_id,
          is_active, published_end, lifecycle_state, effective_end_date, campaign_duration_days,
          last_seen_active_at, inactive_detected_at
        )
        SELECT
          dc.record_id,
          MAX(dc.publisher) AS publisher,
          MAX(dc.published_at) AS published_at,
          MAX(dc.published_date) AS published_date,
          MAX(dc.content_type) AS content_type,
          MAX(dc.content_url) AS content_url,
          MAX(dc.title) AS title,
          MAX(dc.content_text) AS content_text,
          ARRAY_AGG(DISTINCT dc.dashboard_platform IGNORE NULLS) AS platforms,
          ARRAY_AGG(DISTINCT dc.normalized_sponsor IGNORE NULLS) AS sponsors,
          ARRAY_AGG(DISTINCT dc.final_industry IGNORE NULLS) AS industries,
          MAX(dc.media_urls) AS media_urls,
          MAX(dc.meta_ad_id) AS meta_ad_id,
          LOGICAL_OR(IFNULL(dc.is_active, FALSE)) AS is_active,
          MAX(dc.published_end) AS published_end,
          CASE
            WHEN LOGICAL_OR(IFNULL(dc.is_active, FALSE)) THEN 'ACTIVE'
            WHEN MAX(dc.published_end) IS NOT NULL THEN 'INACTIVE'
            WHEN MAX(dc.meta_ad_id) IS NOT NULL THEN 'INACTIVE'
            ELSE 'UNKNOWN'
          END AS lifecycle_state,
          MAX(dc.effective_end_date) AS effective_end_date,
          MAX(dc.campaign_duration_days) AS campaign_duration_days,
          MAX(dc.last_seen_active_at) AS last_seen_active_at,
          MAX(dc.inactive_detected_at) AS inactive_detected_at
        FROM `{project_id}.{dataset}.dashboard_content` dc
        GROUP BY dc.record_id
    """
    logger.info("Stage 2: Materializing `%s.%s.dashboard_content_explorer` ...", project_id, dataset)
    client.query(dce_trunc).result()
    client.query(dce_ins).result()
    dce_elapsed = round(time.perf_counter() - t0, 3)
    sync_results["dashboard_content_explorer"] = {"status": "SUCCESS", "elapsed_sec": dce_elapsed}
    logger.info("Stage 2 Complete: `dashboard_content_explorer` materialized in %.3fs", dce_elapsed)

    # Step 3: Materialize dashboard_analysis_daily
    t0 = time.perf_counter()
    dad_trunc = f"TRUNCATE TABLE `{project_id}.{dataset}.dashboard_analysis_daily`"
    dad_ins = f"""
        INSERT INTO `{project_id}.{dataset}.dashboard_analysis_daily`
        (content_date, analysis_scope, primary_dimension, breakdown_type, breakdown_value, dashboard_platform, content_count, refreshed_at)
        WITH pub_ind_plat AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'industry' AS breakdown_type, COALESCE(final_industry, 'Unclassified') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        pub_ind_all AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'industry' AS breakdown_type, COALESCE(final_industry, 'Unclassified') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value
        ),
        pub_spon_plat AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        pub_spon_all AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY content_date, primary_dimension, breakdown_value
        ),
        pub_fmt_plat AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(display_format, '')) LIKE '%video%' THEN 'Video' WHEN LOWER(COALESCE(display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        pub_fmt_all AS (
            SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(display_format, '')) LIKE '%video%' THEN 'Video' WHEN LOWER(COALESCE(display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value
        ),
        ind_pub_plat AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'publisher' AS breakdown_type, publisher AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        ind_pub_all AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'publisher' AS breakdown_type, publisher AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value
        ),
        ind_spon_plat AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IS NOT NULL AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        ind_spon_all AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IS NOT NULL AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY content_date, primary_dimension, breakdown_value
        ),
        ind_fmt_plat AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(display_format, '')) LIKE '%video%' THEN 'Video' WHEN LOWER(COALESCE(display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
        ),
        ind_fmt_all AS (
            SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(display_format, '')) LIKE '%video%' THEN 'Video' WHEN LOWER(COALESCE(display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
            FROM `{project_id}.{dataset}.dashboard_content`
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IS NOT NULL
            GROUP BY content_date, primary_dimension, breakdown_value
        )
        SELECT * FROM pub_ind_plat
        UNION ALL SELECT * FROM pub_ind_all
        UNION ALL SELECT * FROM pub_spon_plat
        UNION ALL SELECT * FROM pub_spon_all
        UNION ALL SELECT * FROM pub_fmt_plat
        UNION ALL SELECT * FROM pub_fmt_all
        UNION ALL SELECT * FROM ind_pub_plat
        UNION ALL SELECT * FROM ind_pub_all
        UNION ALL SELECT * FROM ind_spon_plat
        UNION ALL SELECT * FROM ind_spon_all
        UNION ALL SELECT * FROM ind_fmt_plat
        UNION ALL SELECT * FROM ind_fmt_all
    """
    logger.info("Stage 3: Materializing `%s.%s.dashboard_analysis_daily` ...", project_id, dataset)
    client.query(dad_trunc).result()
    client.query(dad_ins).result()
    dad_elapsed = round(time.perf_counter() - t0, 3)
    sync_results["dashboard_analysis_daily"] = {"status": "SUCCESS", "elapsed_sec": dad_elapsed}
    logger.info("Stage 3 Complete: `dashboard_analysis_daily` materialized in %.3fs", dad_elapsed)

    # Step 4: Sync dashboard_review & Materialize dashboard_review_weekly
    t0 = time.perf_counter()

    # Stage 4a: Synchronize missing review-needed records from sponsors + industry_output into dashboard_review
    dr_sync_query = f"""
        INSERT INTO `{project_id}.{dataset}.dashboard_review`
        (
            review_item_key,
            record_id,
            publisher,
            content_url,
            title,
            content_text,
            published_at,
            published_date,
            sponsors_raw,
            raw_sponsor,
            resolved_sponsor_id,
            normalized_sponsor,
            sponsor_key,
            final_industry,
            original_review_flag,
            current_review_flag,
            human_review_status,
            human_decision,
            human_reviewed_at,
            confidence_score,
            classification_method,
            review_created_at,
            created_at,
            updated_at
        )
        SELECT
            CONCAT(s.record_id, '|', IFNULL(io.normalized_sponsor, '')) AS review_item_key,
            s.record_id,
            s.publisher,
            s.content_url,
            s.title,
            s.content_text,
            s.published_at,
            DATE(s.published_at, 'Asia/Singapore') AS published_date,
            IFNULL(s.sponsors_raw, CAST([] AS ARRAY<STRING>)) AS sponsors_raw,
            ARRAY_TO_STRING(s.sponsors_raw, ', ') AS raw_sponsor,
            io.resolved_sponsor_id,
            io.normalized_sponsor,
            io.resolved_sponsor_id AS sponsor_key,
            io.final_industry,
            io.review_flag AS original_review_flag,
            io.review_flag AS current_review_flag,
            'Pending' AS human_review_status,
            CAST(NULL AS STRING) AS human_decision,
            CAST(NULL AS TIMESTAMP) AS human_reviewed_at,
            io.confidence_score,
            io.method AS classification_method,
            CURRENT_TIMESTAMP() AS review_created_at,
            CURRENT_TIMESTAMP() AS created_at,
            CURRENT_TIMESTAMP() AS updated_at
        FROM `{project_id}.{dataset}.sponsors` s
        INNER JOIN `{project_id}.{dataset}.industry_output` io ON s.record_id = io.record_id
        WHERE io.review_flag IN ('Resolve', 'Needs Check', 'Check')
          AND NOT EXISTS (
              SELECT 1 FROM `{project_id}.{dataset}.dashboard_review` dr
              WHERE dr.record_id = s.record_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM `{project_id}.{dataset}.deleted_records` d
              WHERE d.record_id = s.record_id
          )
    """
    logger.info("Stage 4a: Syncing missing review records into `%s.%s.dashboard_review` ...", project_id, dataset)
    dr_job = client.query(dr_sync_query)
    dr_job.result()
    dr_new_count = dr_job.num_dml_affected_rows or 0
    logger.info("Stage 4a Complete: Synced %d new review records into `dashboard_review`", dr_new_count)

    # Stage 4b: Materialize dashboard_review_weekly
    drw_trunc = f"TRUNCATE TABLE `{project_id}.{dataset}.dashboard_review_weekly`"
    drw_ins = f"""
        INSERT INTO `{project_id}.{dataset}.dashboard_review_weekly`
        (week_start, new_review_count, completed_review_count)
        WITH review_records AS (
            SELECT
                record_id,
                DATE_TRUNC(DATE(IFNULL(published_at, CURRENT_TIMESTAMP()), 'Asia/Singapore'), WEEK(MONDAY)) AS week_start,
                original_review_flag,
                current_review_flag,
                human_review_status
            FROM `{project_id}.{dataset}.dashboard_review`
        )
        SELECT
            week_start,
            COUNT(DISTINCT CASE WHEN original_review_flag IN ('Needs Check', 'Check', 'Resolve sponsor', 'Resolve', 'Split sponsor') THEN record_id END) AS new_review_count,
            COUNT(DISTINCT CASE WHEN human_review_status = 'Final' OR current_review_flag = 'Human Review' OR human_review_status = 'Approved' THEN record_id END) AS completed_review_count
        FROM review_records
        WHERE week_start IS NOT NULL
        GROUP BY week_start
    """
    logger.info("Stage 4b: Materializing `%s.%s.dashboard_review_weekly` ...", project_id, dataset)
    client.query(drw_trunc).result()
    client.query(drw_ins).result()
    drw_elapsed = round(time.perf_counter() - t0, 3)
    sync_results["dashboard_review_weekly"] = {
        "status": "SUCCESS",
        "new_review_records_synced": dr_new_count,
        "elapsed_sec": drw_elapsed
    }
    logger.info("Stage 4 Complete: `dashboard_review_weekly` materialized in %.3fs", drw_elapsed)

    return sync_results


def verify_pipeline_health(
    client: bigquery.Client,
    project_id: str,
    dataset: str,
    serving_view: str = "v_dashboard_content",
) -> dict:
    logger.info("Starting BIM Serving Sync & Verification for %s.%s", project_id, dataset)

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "dataset": dataset,
        "serving_view": serving_view,
        "checks": {},
        "status": "HEALTHY",
    }

    # 1. Check Table Counts & Unclassified Records
    count_query = f"""
        WITH
        sponsors_total AS (
          SELECT COUNT(*) as total_sponsors FROM `{project_id}.{dataset}.sponsors`
        ),
        deleted_total AS (
          SELECT COUNT(*) as total_deleted FROM `{project_id}.{dataset}.deleted_records`
        ),
        industry_total AS (
          SELECT 
            COUNT(*) as total_industry_rows,
            COUNT(DISTINCT record_id) as total_classified_records,
            COUNTIF(method LIKE 'human_review%') as total_human_reviews
          FROM `{project_id}.{dataset}.industry_output`
        ),
        review_total AS (
          SELECT 
            COUNT(*) as total_reviews,
            COUNTIF(human_review_status = 'Pending') as pending_reviews,
            COUNTIF(human_review_status = 'Approved') as approved_reviews
          FROM `{project_id}.{dataset}.dashboard_review`
        ),
        unclassified AS (
          SELECT COUNT(DISTINCT s.record_id) as unclassified_count
          FROM `{project_id}.{dataset}.sponsors` s
          WHERE NOT EXISTS (
            SELECT 1 FROM `{project_id}.{dataset}.industry_output` io
            WHERE io.record_id = s.record_id
          )
          AND NOT EXISTS (
            SELECT 1 FROM `{project_id}.{dataset}.deleted_records` d
            WHERE d.record_id = s.record_id
          )
        )
        SELECT *
        FROM sponsors_total
        CROSS JOIN deleted_total
        CROSS JOIN industry_total
        CROSS JOIN review_total
        CROSS JOIN unclassified
    """

    logger.info("Executing table integrity query...")
    try:
        t0 = time.perf_counter()
        job = client.query(count_query)
        res = list(job.result())
        q_elapsed = time.perf_counter() - t0
        if res:
            row = res[0]
            report["checks"]["data_counts"] = {
                "total_sponsors": row.total_sponsors,
                "total_deleted_tombstones": row.total_deleted,
                "total_industry_output_rows": row.total_industry_rows,
                "total_classified_records": row.total_classified_records,
                "total_human_reviews": row.total_human_reviews,
                "total_dashboard_reviews": row.total_reviews,
                "pending_reviews": row.pending_reviews,
                "approved_reviews": row.approved_reviews,
                "unclassified_records_remaining": row.unclassified_count,
                "query_latency_sec": round(q_elapsed, 3),
            }
            logger.info("Table Counts Check: %s", json.dumps(report["checks"]["data_counts"], indent=2))
            if row.unclassified_count > 0:
                logger.warning("Found %d unclassified sponsor records remaining", row.unclassified_count)
        else:
            report["checks"]["data_counts"] = {"status": "EMPTY"}
    except Exception as e:
        logger.error("Data counts query failed: %s", e)
        report["checks"]["data_counts"] = {"status": "ERROR", "error": str(e)}
        report["status"] = "DEGRADED"

    # 2. Check Serving View Performance & Health
    view_query = f"""
        SELECT 
          COUNT(*) as total_view_rows,
          COUNT(DISTINCT record_id) as distinct_records,
          COUNTIF(normalized_sponsor IS NOT NULL) as records_with_sponsor,
          COUNTIF(final_industry IS NOT NULL) as records_with_industry,
          COUNTIF(missing_classification = TRUE) as missing_classification_count
        FROM `{project_id}.{dataset}.{serving_view}`
    """

    logger.info("Testing serving view `%s.%s.%s` ...", project_id, dataset, serving_view)
    try:
        t0 = time.perf_counter()
        view_job = client.query(view_query)
        view_res = list(view_job.result())
        view_elapsed = time.perf_counter() - t0
        if view_res:
            vrow = view_res[0]
            report["checks"]["serving_view"] = {
                "view_name": serving_view,
                "total_view_rows": vrow.total_view_rows,
                "distinct_records": vrow.distinct_records,
                "records_with_sponsor": vrow.records_with_sponsor,
                "records_with_industry": vrow.records_with_industry,
                "missing_classification_count": vrow.missing_classification_count,
                "query_latency_sec": round(view_elapsed, 3),
                "status": "HEALTHY",
            }
            logger.info("Serving View Check: %s", json.dumps(report["checks"]["serving_view"], indent=2))
        else:
            report["checks"]["serving_view"] = {"status": "EMPTY"}
    except Exception as e:
        logger.error("Serving view query failed: %s", e)
        report["checks"]["serving_view"] = {"status": "ERROR", "error": str(e)}
        report["status"] = "UNHEALTHY"

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="BIM Serving Sync & Health Verification")
    parser.add_argument("--gcp-project", default=os.getenv("GCP_PROJECT", "asiaone-generative-ai"))
    parser.add_argument("--dataset", default=os.getenv("BQ_DATASET", "branded_content"))
    parser.add_argument("--view", default=os.getenv("SERVING_VIEW", "v_dashboard_content"))
    parser.add_argument("--skip-refresh", action="store_true", help="Skip physical serving table refresh and only run health audit")
    args = parser.parse_args()

    client = get_bq_client(args.gcp_project)

    # 1. Refresh Physical Serving Tables
    if not args.skip_refresh:
        refresh_results = refresh_physical_serving_tables(
            client=client,
            project_id=args.gcp_project,
            dataset=args.dataset,
            serving_view=args.view,
        )
        logger.info("Physical serving tables refresh summary: %s", json.dumps(refresh_results))

    # 2. Run Pipeline Health & Integrity Verification
    report = verify_pipeline_health(
        client=client,
        project_id=args.gcp_project,
        dataset=args.dataset,
        serving_view=args.view,
    )

    print("\n" + "=" * 60)
    print("BIM SERVING SYNC VERIFICATION REPORT")
    print("=" * 60)
    print(json.dumps(report, indent=2))
    print("=" * 60)

    if report["status"] == "UNHEALTHY":
        logger.error("Serving verification failed with status: UNHEALTHY")
        return 1

    logger.info("Serving sync & verification finished successfully with status: %s", report["status"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
