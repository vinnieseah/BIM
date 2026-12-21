"""
BIM V3.0 Consolidated BigQuery Database Client.
Provides high-performance, non-destructive BigQuery operations:
- Atomic MERGE for sponsored content placements (preserving review status, human edits, and soft deletions)
- Atomic MERGE for industry classification outputs
- Atomic MERGE for Telegram performance metrics observations
- Batch loading and query helpers for dictionary, pending records, and due metrics
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from google.cloud import bigquery

import config

logger = logging.getLogger("bim.database")

_CLIENT: Optional[bigquery.Client] = None


def get_bigquery_client(project: Optional[str] = None) -> bigquery.Client:
    """Returns singleton BigQuery client."""
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = bigquery.Client(project=project or config.GCP_PROJECT)
    return _CLIENT


def fetch_dictionary(client: Optional[bigquery.Client] = None) -> pd.DataFrame:
    """Loads authoritative sponsor dictionary from BigQuery."""
    bq = client or get_bigquery_client()
    query = f"""
    SELECT sponsor_id, true_name, primary_industry, aliases, combined_name_pool, subsumed_under_id, is_event
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_DICTIONARY_TABLE}`
    """
    rows = [dict(r) for r in bq.query(query).result()]
    return pd.DataFrame(rows)


def merge_sponsors(
    records: List[Dict[str, Any]],
    client: Optional[bigquery.Client] = None,
) -> int:
    """
    Merges sponsored content records into branded_content.sponsors.
    Preserves existing analyst reviews, human edits, and soft-deletion flags.
    """
    if not records:
        return 0

    bq = client or get_bigquery_client()
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`"

    # Prepare JSON rows for batch insertion into staging or direct parameterized query
    now_iso = datetime.now(timezone.utc).isoformat()
    rows_to_insert = []
    for r in records:
        pub_at = r.get("published_at")
        if isinstance(pub_at, datetime):
            pub_at_str = pub_at.isoformat()
        else:
            pub_at_str = str(pub_at) if pub_at else None

        rows_to_insert.append({
            "record_id": str(r.get("record_id")),
            "source_platform": [r.get("platform", "website")] if isinstance(r.get("platform"), str) else r.get("source_platform", ["website"]),
            "content_type": str(r.get("content_type", "article")),
            "publisher": str(r.get("publisher", "")),
            "content_url": str(r.get("content_url") or r.get("url") or ""),
            "title": str(r.get("title") or ""),
            "content_text": str(r.get("content_text") or r.get("content") or ""),
            "published_at": pub_at_str,
            "published_end": None,
            "sponsors_raw": r.get("sponsors_raw") or r.get("raw_sponsors") or [],
            "media_urls": r.get("media_urls") or [],
            "scraped_at": now_iso,
            "native_post_id": r.get("native_post_id"),
            "native_url": r.get("native_url"),
            "author_id": r.get("author_id"),
            "author_name": r.get("author_name"),
            "sponsorship_evidence": r.get("sponsorship_evidence"),
            "disclosure_type": r.get("disclosure_type"),
            "campaign_id": r.get("campaign_id"),
            "package_id": r.get("package_id"),
        })

    # Execute MERGE query using UNNEST array of STRUCT
    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        record_id,
        source_platform,
        content_type,
        publisher,
        content_url,
        title,
        content_text,
        TIMESTAMP(published_at) AS published_at,
        TIMESTAMP(published_end) AS published_end,
        sponsors_raw,
        media_urls,
        TIMESTAMP(scraped_at) AS scraped_at,
        native_post_id,
        native_url,
        author_id,
        author_name,
        sponsorship_evidence,
        disclosure_type,
        campaign_id,
        package_id
      FROM UNNEST(@records)
    ) AS S
    ON T.record_id = S.record_id
    WHEN MATCHED THEN
      UPDATE SET
        sponsors_raw = S.sponsors_raw,
        sponsorship_evidence = COALESCE(S.sponsorship_evidence, T.sponsorship_evidence),
        native_post_id = COALESCE(S.native_post_id, T.native_post_id),
        native_url = COALESCE(S.native_url, T.native_url),
        disclosure_type = COALESCE(S.disclosure_type, T.disclosure_type),
        campaign_id = COALESCE(S.campaign_id, T.campaign_id),
        package_id = COALESCE(S.package_id, T.package_id),
        scraped_at = S.scraped_at
    WHEN NOT MATCHED THEN
      INSERT (
        record_id, source_platform, content_type, publisher, content_url, title,
        content_text, published_at, published_end, sponsors_raw, media_urls,
        scraped_at, review_status, native_post_id, native_url, author_id,
        author_name, sponsorship_evidence, disclosure_type, campaign_id, package_id
      )
      VALUES (
        S.record_id, S.source_platform, S.content_type, S.publisher, S.content_url, S.title,
        S.content_text, S.published_at, S.published_end, S.sponsors_raw, S.media_urls,
        S.scraped_at, 'pending', S.native_post_id, S.native_url, S.author_id,
        S.author_name, S.sponsorship_evidence, S.disclosure_type, S.campaign_id, S.package_id
      )
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter(
                "records",
                bigquery.enums.SqlTypeNames.STRUCT,
                [
                    bigquery.StructQueryParameter(
                        None,
                        bigquery.ScalarQueryParameter("record_id", bigquery.enums.SqlTypeNames.STRING, r["record_id"]),
                        bigquery.ArrayQueryParameter("source_platform", bigquery.enums.SqlTypeNames.STRING, r["source_platform"]),
                        bigquery.ScalarQueryParameter("content_type", bigquery.enums.SqlTypeNames.STRING, r["content_type"]),
                        bigquery.ScalarQueryParameter("publisher", bigquery.enums.SqlTypeNames.STRING, r["publisher"]),
                        bigquery.ScalarQueryParameter("content_url", bigquery.enums.SqlTypeNames.STRING, r["content_url"]),
                        bigquery.ScalarQueryParameter("title", bigquery.enums.SqlTypeNames.STRING, r["title"]),
                        bigquery.ScalarQueryParameter("content_text", bigquery.enums.SqlTypeNames.STRING, r["content_text"]),
                        bigquery.ScalarQueryParameter("published_at", bigquery.enums.SqlTypeNames.STRING, r["published_at"]),
                        bigquery.ScalarQueryParameter("published_end", bigquery.enums.SqlTypeNames.STRING, r["published_end"]),
                        bigquery.ArrayQueryParameter("sponsors_raw", bigquery.enums.SqlTypeNames.STRING, r["sponsors_raw"]),
                        bigquery.ArrayQueryParameter("media_urls", bigquery.enums.SqlTypeNames.STRING, r["media_urls"]),
                        bigquery.ScalarQueryParameter("scraped_at", bigquery.enums.SqlTypeNames.STRING, r["scraped_at"]),
                        bigquery.ScalarQueryParameter("native_post_id", bigquery.enums.SqlTypeNames.STRING, r["native_post_id"]),
                        bigquery.ScalarQueryParameter("native_url", bigquery.enums.SqlTypeNames.STRING, r["native_url"]),
                        bigquery.ScalarQueryParameter("author_id", bigquery.enums.SqlTypeNames.STRING, r["author_id"]),
                        bigquery.ScalarQueryParameter("author_name", bigquery.enums.SqlTypeNames.STRING, r["author_name"]),
                        bigquery.ScalarQueryParameter("sponsorship_evidence", bigquery.enums.SqlTypeNames.STRING, r["sponsorship_evidence"]),
                        bigquery.ScalarQueryParameter("disclosure_type", bigquery.enums.SqlTypeNames.STRING, r["disclosure_type"]),
                        bigquery.ScalarQueryParameter("campaign_id", bigquery.enums.SqlTypeNames.STRING, r["campaign_id"]),
                        bigquery.ScalarQueryParameter("package_id", bigquery.enums.SqlTypeNames.STRING, r["package_id"]),
                    )
                    for r in rows_to_insert
                ],
            )
        ]
    )

    query_job = bq.query(merge_sql, job_config=job_config)
    query_job.result()
    affected = query_job.num_dml_affected_rows or len(rows_to_insert)
    logger.info(f"Merged {affected} records into {target_table}.")
    return affected


def merge_industry_output(
    outputs: List[Dict[str, Any]],
    client: Optional[bigquery.Client] = None,
) -> int:
    """Merges classification output rows into branded_content.industry_output."""
    if not outputs:
        return 0

    bq = client or get_bigquery_client()
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_INDUSTRY_OUTPUT_TABLE}`"

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        output_id,
        record_id,
        resolved_sponsor_id,
        normalized_sponsor,
        final_industry,
        confidence_score,
        review_flag,
        method,
        TIMESTAMP(processed_at) AS processed_at
      FROM UNNEST(@outputs)
    ) AS S
    ON T.output_id = S.output_id OR (T.record_id = S.record_id AND T.normalized_sponsor = S.normalized_sponsor)
    WHEN MATCHED THEN
      UPDATE SET
        resolved_sponsor_id = S.resolved_sponsor_id,
        final_industry = S.final_industry,
        confidence_score = S.confidence_score,
        review_flag = S.review_flag,
        method = S.method,
        processed_at = S.processed_at
    WHEN NOT MATCHED THEN
      INSERT (
        output_id, record_id, resolved_sponsor_id, normalized_sponsor,
        final_industry, confidence_score, review_flag, method, processed_at
      )
      VALUES (
        S.output_id, S.record_id, S.resolved_sponsor_id, S.normalized_sponsor,
        S.final_industry, S.confidence_score, S.review_flag, S.method, S.processed_at
      )
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter(
                "outputs",
                bigquery.enums.SqlTypeNames.STRUCT,
                [
                    bigquery.StructQueryParameter(
                        None,
                        bigquery.ScalarQueryParameter("output_id", bigquery.enums.SqlTypeNames.STRING, str(o.get("output_id"))),
                        bigquery.ScalarQueryParameter("record_id", bigquery.enums.SqlTypeNames.STRING, str(o.get("record_id"))),
                        bigquery.ScalarQueryParameter("resolved_sponsor_id", bigquery.enums.SqlTypeNames.STRING, o.get("resolved_sponsor_id")),
                        bigquery.ScalarQueryParameter("normalized_sponsor", bigquery.enums.SqlTypeNames.STRING, o.get("normalized_sponsor")),
                        bigquery.ScalarQueryParameter("final_industry", bigquery.enums.SqlTypeNames.STRING, o.get("final_industry")),
                        bigquery.ScalarQueryParameter("confidence_score", bigquery.enums.SqlTypeNames.FLOAT64, float(o.get("confidence_score") or 0.0)),
                        bigquery.ScalarQueryParameter("review_flag", bigquery.enums.SqlTypeNames.STRING, o.get("review_flag", "Resolve")),
                        bigquery.ScalarQueryParameter("method", bigquery.enums.SqlTypeNames.STRING, o.get("method")),
                        bigquery.ScalarQueryParameter(
                            "processed_at",
                            bigquery.enums.SqlTypeNames.STRING,
                            o.get("processed_at").isoformat() if isinstance(o.get("processed_at"), datetime) else str(o.get("processed_at")),
                        ),
                    )
                    for o in outputs
                ],
            )
        ]
    )

    query_job = bq.query(merge_sql, job_config=job_config)
    query_job.result()
    affected = query_job.num_dml_affected_rows or len(outputs)
    logger.info(f"Merged {affected} classification outputs into {target_table}.")
    return affected


def merge_metrics(
    observations: List[Dict[str, Any]],
    client: Optional[bigquery.Client] = None,
) -> int:
    """Merges Telegram metrics observations into branded_content.sponsored_post_metrics."""
    if not observations:
        return 0

    bq = client or get_bigquery_client()
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_METRICS_TABLE}`"

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        observation_id,
        post_id,
        platform,
        checkpoint_interval,
        TIMESTAMP(captured_at) AS captured_at,
        views,
        forwards,
        reactions,
        status,
        ROUND(view_velocity_per_hour, 2) AS view_velocity_per_hour
      FROM UNNEST(@observations)
    ) AS S
    ON T.post_id = S.post_id AND T.checkpoint_interval = S.checkpoint_interval
    WHEN MATCHED THEN
      UPDATE SET
        views = S.views,
        forwards = S.forwards,
        reactions = S.reactions,
        status = S.status,
        captured_at = S.captured_at,
        view_velocity_per_hour = S.view_velocity_per_hour
    WHEN NOT MATCHED THEN
      INSERT (
        observation_id, post_id, platform, checkpoint_interval,
        captured_at, views, forwards, reactions, status, view_velocity_per_hour
      )
      VALUES (
        S.observation_id, S.post_id, S.platform, S.checkpoint_interval,
        S.captured_at, S.views, S.forwards, S.reactions, S.status, S.view_velocity_per_hour
      )
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter(
                "observations",
                bigquery.enums.SqlTypeNames.STRUCT,
                [
                    bigquery.StructQueryParameter(
                        None,
                        bigquery.ScalarQueryParameter("observation_id", bigquery.enums.SqlTypeNames.STRING, str(obs.get("observation_id"))),
                        bigquery.ScalarQueryParameter("post_id", bigquery.enums.SqlTypeNames.STRING, str(obs.get("post_id"))),
                        bigquery.ScalarQueryParameter("platform", bigquery.enums.SqlTypeNames.STRING, obs.get("platform", "telegram")),
                        bigquery.ScalarQueryParameter("checkpoint_interval", bigquery.enums.SqlTypeNames.STRING, obs.get("checkpoint_interval")),
                        bigquery.ScalarQueryParameter("captured_at", bigquery.enums.SqlTypeNames.STRING, str(obs.get("captured_at"))),
                        bigquery.ScalarQueryParameter("views", bigquery.enums.SqlTypeNames.INT64, obs.get("views")),
                        bigquery.ScalarQueryParameter("forwards", bigquery.enums.SqlTypeNames.INT64, obs.get("forwards")),
                        bigquery.ScalarQueryParameter("reactions", bigquery.enums.SqlTypeNames.INT64, obs.get("reactions")),
                        bigquery.ScalarQueryParameter("status", bigquery.enums.SqlTypeNames.STRING, obs.get("status")),
                        bigquery.ScalarQueryParameter("view_velocity_per_hour", bigquery.enums.SqlTypeNames.FLOAT64, obs.get("view_velocity_per_hour")),
                    )
                    for obs in observations
                ],
            )
        ]
    )

    query_job = bq.query(merge_sql, job_config=job_config)
    query_job.result()
    affected = query_job.num_dml_affected_rows or len(observations)
    logger.info(f"Merged {affected} metrics observations into {target_table}.")
    return affected


def fetch_pending_classifications(
    client: Optional[bigquery.Client] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """Retrieves sponsored content records lacking active industry classification."""
    bq = client or get_bigquery_client()
    query = f"""
    SELECT s.record_id, s.publisher, s.source_platform, s.title, s.content_text,
           s.content_url, s.sponsors_raw, s.published_at, s.sponsorship_evidence
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    LEFT JOIN `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_INDUSTRY_OUTPUT_TABLE}` io
      ON s.record_id = io.record_id
    WHERE io.record_id IS NULL
      AND s.deleted_at IS NULL
    ORDER BY s.published_at DESC
    LIMIT {limit}
    """
    return [dict(r) for r in bq.query(query).result()]


def fetch_due_metrics_posts(
    client: Optional[bigquery.Client] = None,
    as_of: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Retrieves Telegram sponsored posts that have pending/due checkpoints."""
    bq = client or get_bigquery_client()
    query = f"""
    SELECT s.record_id, s.publisher, s.native_post_id, s.native_url, s.content_url, s.published_at
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    WHERE 'telegram' IN UNNEST(s.source_platform)
      AND s.published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 72 HOUR)
      AND s.deleted_at IS NULL
    """
    return [dict(r) for r in bq.query(query).result()]
