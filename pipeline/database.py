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
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from google.cloud import bigquery

from pipeline import config

logger = logging.getLogger("bim.database")

_CLIENT: Optional[bigquery.Client] = None


def get_bigquery_client(project: Optional[str] = None, location: Optional[str] = None) -> bigquery.Client:
    """Returns BigQuery client."""
    global _CLIENT
    if location:
        return bigquery.Client(project=project or config.GCP_PROJECT, location=location)
    if _CLIENT is None:
        _CLIENT = bigquery.Client(project=project or config.GCP_PROJECT)
    return _CLIENT


def fetch_dictionary(client: Optional[bigquery.Client] = None) -> pd.DataFrame:
    """Loads authoritative sponsor dictionary from BigQuery."""
    bq = client or get_bigquery_client()
    query = f"""
    SELECT sponsor_id, true_name, primary_industry, aliases, subsumed_under_id, entity_type, (entity_type = 'EVENT') AS is_event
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
    """
    Merges classification outputs directly into branded_content.sponsors,
    consolidating single and multi-sponsor classification metadata.
    """
    if not outputs:
        return 0

    bq = client or get_bigquery_client(location="asia-southeast1")
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`"

    # Group classification outputs by record_id to support multi-sponsor placements
    by_record: Dict[str, List[Dict[str, Any]]] = {}
    for o in outputs:
        rec_id = str(o.get("record_id") or "")
        if rec_id:
            by_record.setdefault(rec_id, []).append(o)

    records_to_merge = []
    for rec_id, group in by_record.items():
        primary = group[0]
        p_at = primary.get("processed_at")
        if isinstance(p_at, datetime):
            p_at_str = p_at.isoformat()
        else:
            p_at_str = str(p_at) if p_at else datetime.now(timezone.utc).isoformat()

        struct_items = []
        for item in group:
            it_at = item.get("processed_at")
            if isinstance(it_at, datetime):
                it_at_str = it_at.isoformat()
            else:
                it_at_str = str(it_at) if it_at else p_at_str

            struct_items.append({
                "output_id": str(item.get("output_id") or uuid.uuid4()),
                "resolved_sponsor_id": item.get("resolved_sponsor_id"),
                "normalized_sponsor": str(item.get("normalized_sponsor") or ""),
                "final_industry": item.get("final_industry"),
                "confidence_score": float(item.get("confidence_score") or 0.0),
                "review_flag": str(item.get("review_flag") or "Resolve"),
                "method": str(item.get("method") or ""),
                "processed_at": it_at_str,
                "resolution_status": str(item.get("resolution_status") or "resolved" if item.get("resolved_sponsor_id") else "pending"),
            })

        records_to_merge.append({
            "record_id": rec_id,
            "resolved_sponsor_id": primary.get("resolved_sponsor_id"),
            "normalized_sponsor": primary.get("normalized_sponsor"),
            "final_industry": primary.get("final_industry"),
            "confidence_score": float(primary.get("confidence_score") or 0.0),
            "review_flag": str(primary.get("review_flag") or "Resolve"),
            "method": str(primary.get("method") or ""),
            "resolution_status": str(primary.get("resolution_status") or "resolved" if primary.get("resolved_sponsor_id") else "pending"),
            "processed_at": p_at_str,
            "classifications": struct_items,
        })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        record_id,
        resolved_sponsor_id,
        normalized_sponsor,
        final_industry,
        confidence_score,
        review_flag,
        method,
        resolution_status,
        TIMESTAMP(processed_at) AS classified_at,
        ARRAY(
          SELECT AS STRUCT
            c.output_id,
            c.resolved_sponsor_id,
            c.normalized_sponsor,
            c.final_industry,
            c.confidence_score,
            c.review_flag,
            c.method,
            c.resolution_status,
            TIMESTAMP(c.processed_at) AS processed_at
          FROM UNNEST(classifications) c
        ) AS classifications
      FROM UNNEST(@records)
    ) AS S
    ON T.record_id = S.record_id
    WHEN MATCHED AND NOT (COALESCE(T.review_status, '') = 'Completed' OR COALESCE(T.method, '') LIKE '%Manual%' OR COALESCE(T.method, '') LIKE '%HITL%') THEN
      UPDATE SET
        resolved_sponsor_id = S.resolved_sponsor_id,
        normalized_sponsor = S.normalized_sponsor,
        final_industry = S.final_industry,
        confidence_score = S.confidence_score,
        review_flag = S.review_flag,
        method = S.method,
        resolution_status = S.resolution_status,
        classified_at = S.classified_at,
        classifications = S.classifications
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
                        bigquery.ScalarQueryParameter("resolved_sponsor_id", bigquery.enums.SqlTypeNames.STRING, r["resolved_sponsor_id"]),
                        bigquery.ScalarQueryParameter("normalized_sponsor", bigquery.enums.SqlTypeNames.STRING, r["normalized_sponsor"]),
                        bigquery.ScalarQueryParameter("final_industry", bigquery.enums.SqlTypeNames.STRING, r["final_industry"]),
                        bigquery.ScalarQueryParameter("confidence_score", bigquery.enums.SqlTypeNames.FLOAT64, r["confidence_score"]),
                        bigquery.ScalarQueryParameter("review_flag", bigquery.enums.SqlTypeNames.STRING, r["review_flag"]),
                        bigquery.ScalarQueryParameter("method", bigquery.enums.SqlTypeNames.STRING, r["method"]),
                        bigquery.ScalarQueryParameter("resolution_status", bigquery.enums.SqlTypeNames.STRING, r["resolution_status"]),
                        bigquery.ScalarQueryParameter("processed_at", bigquery.enums.SqlTypeNames.STRING, r["processed_at"]),
                        bigquery.ArrayQueryParameter(
                            "classifications",
                            bigquery.enums.SqlTypeNames.STRUCT,
                            [
                                bigquery.StructQueryParameter(
                                    None,
                                    bigquery.ScalarQueryParameter("output_id", bigquery.enums.SqlTypeNames.STRING, c["output_id"]),
                                    bigquery.ScalarQueryParameter("resolved_sponsor_id", bigquery.enums.SqlTypeNames.STRING, c["resolved_sponsor_id"]),
                                    bigquery.ScalarQueryParameter("normalized_sponsor", bigquery.enums.SqlTypeNames.STRING, c["normalized_sponsor"]),
                                    bigquery.ScalarQueryParameter("final_industry", bigquery.enums.SqlTypeNames.STRING, c["final_industry"]),
                                    bigquery.ScalarQueryParameter("confidence_score", bigquery.enums.SqlTypeNames.FLOAT64, c["confidence_score"]),
                                    bigquery.ScalarQueryParameter("review_flag", bigquery.enums.SqlTypeNames.STRING, c["review_flag"]),
                                    bigquery.ScalarQueryParameter("method", bigquery.enums.SqlTypeNames.STRING, c["method"]),
                                    bigquery.ScalarQueryParameter("resolution_status", bigquery.enums.SqlTypeNames.STRING, c["resolution_status"]),
                                    bigquery.ScalarQueryParameter("processed_at", bigquery.enums.SqlTypeNames.STRING, c["processed_at"]),
                                )
                                for c in r["classifications"]
                            ],
                        ),
                    )
                    for r in records_to_merge
                ],
            )
        ]
    )

    query_job = bq.query(merge_sql, job_config=job_config)
    query_job.result()
    affected = query_job.num_dml_affected_rows or len(records_to_merge)
    logger.info(f"Merged {affected} classification outputs directly into {target_table}.")
    return affected


def merge_metrics(
    observations: List[Dict[str, Any]],
    client: Optional[bigquery.Client] = None,
) -> int:
    """Merges Telegram metrics observations into raw_ingestion.telegram_metrics."""
    if not observations:
        return 0

    bq = client or get_bigquery_client(location="US")
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.telegram_metrics`"

    formatted_obs = []
    for obs in observations:
        ch = obs.get("channel")
        mid = obs.get("message_id")
        nid = str(obs.get("native_post_id") or obs.get("post_id") or "")
        if not ch or mid is None:
            if ":" in nid:
                parts = nid.split(":")
                ch = ch or parts[0]
                try:
                    mid = mid if mid is not None else int(parts[1])
                except Exception:
                    pass
            elif "_" in nid:
                parts = nid.split("_")
                ch = ch or parts[-2]
                try:
                    mid = mid if mid is not None else int(parts[-1])
                except Exception:
                    pass
        ch = ch or "unknown"
        mid = int(mid) if mid is not None else 0
        rec_id = obs.get("record_id") or f"metrics_{ch}_{mid}_{obs.get('checkpoint', '1h')}"

        formatted_obs.append({
            "record_id": rec_id,
            "native_post_id": str(obs.get("native_post_id") or f"{ch}:{mid}"),
            "channel": str(ch),
            "message_id": mid,
            "checkpoint": str(obs.get("checkpoint") or obs.get("checkpoint_interval") or "1h"),
            "captured_at": str(obs.get("captured_at") or datetime.now(timezone.utc).isoformat()),
            "post_age_seconds": obs.get("post_age_seconds"),
            "views": obs.get("views"),
            "forwards": obs.get("forwards"),
            "reactions": obs.get("reactions"),
            "comments": obs.get("comments"),
            "status": str(obs.get("status") or obs.get("checkpoint_status") or "captured"),
        })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        record_id,
        native_post_id,
        channel,
        message_id,
        checkpoint,
        TIMESTAMP(captured_at) AS captured_at,
        post_age_seconds,
        views,
        forwards,
        reactions,
        comments,
        status
      FROM UNNEST(@observations)
    ) AS S
    ON T.channel = S.channel AND T.message_id = S.message_id AND T.checkpoint = S.checkpoint
    WHEN MATCHED THEN
      UPDATE SET
        views = S.views,
        forwards = S.forwards,
        reactions = S.reactions,
        comments = S.comments,
        status = S.status,
        captured_at = S.captured_at,
        post_age_seconds = S.post_age_seconds
    WHEN NOT MATCHED THEN
      INSERT (
        record_id, native_post_id, channel, message_id, checkpoint,
        captured_at, post_age_seconds, views, forwards, reactions, comments, status
      )
      VALUES (
        S.record_id, S.native_post_id, S.channel, S.message_id, S.checkpoint,
        S.captured_at, S.post_age_seconds, S.views, S.forwards, S.reactions, S.comments, S.status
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
                        bigquery.ScalarQueryParameter("record_id", bigquery.enums.SqlTypeNames.STRING, str(o["record_id"])),
                        bigquery.ScalarQueryParameter("native_post_id", bigquery.enums.SqlTypeNames.STRING, str(o["native_post_id"])),
                        bigquery.ScalarQueryParameter("channel", bigquery.enums.SqlTypeNames.STRING, str(o["channel"])),
                        bigquery.ScalarQueryParameter("message_id", bigquery.enums.SqlTypeNames.INT64, int(o["message_id"])),
                        bigquery.ScalarQueryParameter("checkpoint", bigquery.enums.SqlTypeNames.STRING, str(o["checkpoint"])),
                        bigquery.ScalarQueryParameter("captured_at", bigquery.enums.SqlTypeNames.STRING, str(o["captured_at"])),
                        bigquery.ScalarQueryParameter("post_age_seconds", bigquery.enums.SqlTypeNames.INT64, o["post_age_seconds"]),
                        bigquery.ScalarQueryParameter("views", bigquery.enums.SqlTypeNames.INT64, o["views"]),
                        bigquery.ScalarQueryParameter("forwards", bigquery.enums.SqlTypeNames.INT64, o["forwards"]),
                        bigquery.ScalarQueryParameter("reactions", bigquery.enums.SqlTypeNames.INT64, o["reactions"]),
                        bigquery.ScalarQueryParameter("comments", bigquery.enums.SqlTypeNames.INT64, o["comments"]),
                        bigquery.ScalarQueryParameter("status", bigquery.enums.SqlTypeNames.STRING, str(o["status"])),
                    )
                    for o in formatted_obs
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
    bq = client or get_bigquery_client(location="asia-southeast1")
    query = f"""
    SELECT s.record_id, s.publisher, s.source_platform, s.title, s.content_text,
           s.content_url, s.sponsors_raw, s.published_at, s.sponsorship_evidence
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    WHERE s.final_industry IS NULL
      AND s.deleted_at IS NULL
    ORDER BY s.published_at DESC
    LIMIT {limit}
    """
    return [dict(r) for r in bq.query(query).result()]


def fetch_due_metrics_posts(
    client: Optional[bigquery.Client] = None,
    as_of: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Retrieves Telegram sponsored and potentially sponsored posts (including unresolved) that have pending/due checkpoints."""
    bq_asia = client or get_bigquery_client(location="asia-southeast1")
    bq_us = get_bigquery_client(location="US")
    posts_by_id: Dict[str, Dict[str, Any]] = {}

    # 1. Confirmed and unresolved sponsored posts in branded_content.sponsors
    try:
        query = f"""
        SELECT s.record_id, s.publisher, s.native_post_id, s.native_url, s.content_url, s.published_at
        FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
        WHERE 'telegram' IN UNNEST(s.source_platform)
          AND s.published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 49 HOUR)
          AND s.deleted_at IS NULL
        """
        for r in bq_asia.query(query).result():
            p = dict(r)
            key = str(p.get("native_post_id") or p.get("record_id") or "")
            if key:
                posts_by_id[key] = p
    except Exception as e:
        logger.warning(f"Could not query branded_content.sponsors for due metrics: {e}")

    # 2. Potentially sponsored and newly ingested posts from raw_ingestion.telegram_posts
    try:
        raw_q = f"""
        SELECT post_id, channel, message_id, publisher, post_url, published_at, views, forwards, reactions_count
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
        WHERE published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 49 HOUR)
          AND is_sponsored = TRUE
        """
        for r in bq_us.query(raw_q).result():
            nid = f"{r.channel}:{r.message_id}"
            pid = str(r.post_id)
            matched = posts_by_id.get(nid) or posts_by_id.get(pid)
            if matched:
                matched["views"] = r.views
                matched["forwards"] = r.forwards
                matched["reactions"] = r.reactions_count
            else:
                posts_by_id[nid] = {
                    "record_id": pid,
                    "publisher": r.publisher,
                    "native_post_id": nid,
                    "native_url": r.post_url,
                    "content_url": r.post_url,
                    "published_at": r.published_at,
                    "views": r.views,
                    "forwards": r.forwards,
                    "reactions": r.reactions_count,
                }
    except Exception as e:
        logger.warning(f"Could not enrich metrics from raw_ingestion.telegram_posts: {e}")

    return list(posts_by_id.values())


def merge_raw_telegram_posts(
    posts: List[Dict[str, Any]],
    client: Optional[bigquery.Client] = None,
) -> int:
    """Merges raw Telegram posts into raw_ingestion.telegram_posts deduplicated on post_id."""
    if not posts:
        return 0

    bq = client or get_bigquery_client(location="US")
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`"

    now_iso = datetime.now(timezone.utc).isoformat()
    rows = []
    for p in posts:
        ch = str(p.get("channel") or "").lower().replace("@", "").strip()
        mid = int(p.get("message_id") or 0)
        post_id = f"telegram_{ch}_{mid}"
        pub = config.normalize_publisher(config.CONFIGURED_TELEGRAM_CHANNELS.get(ch, ch)) or ch

        rows.append({
            "post_id": post_id,
            "channel": ch,
            "channel_id": str(p.get("channel_id") or ch),
            "message_id": mid,
            "publisher": pub,
            "post_url": p.get("post_url") or f"https://t.me/{ch}/{mid}",
            "published_at": str(p.get("published_at")),
            "text": str(p.get("text") or ""),
            "views": p.get("views"),
            "forwards": p.get("forwards"),
            "reactions_count": p.get("reactions") or p.get("reactions_count") or 0,
            "media_urls": p.get("media_urls") or [],
            "destination_urls": p.get("destination_urls") or [],
            "is_sponsored": bool(p.get("is_sponsored", False)),
            "sponsors_raw": p.get("sponsors_raw") or [],
            "sponsorship_evidence": p.get("sponsorship_evidence"),
            "raw_data": str(p.get("raw_data")) if p.get("raw_data") else None,
            "loaded_at": now_iso,
            "updated_at": now_iso,
        })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        post_id, channel, channel_id, message_id, publisher, post_url,
        TIMESTAMP(published_at) AS published_at, text, views, forwards,
        reactions_count, media_urls, destination_urls, is_sponsored,
        sponsors_raw, sponsorship_evidence,
        SAFE.PARSE_JSON(raw_data) AS raw_data,
        TIMESTAMP(loaded_at) AS loaded_at,
        TIMESTAMP(updated_at) AS updated_at
      FROM UNNEST(@posts)
    ) AS S
    ON T.post_id = S.post_id
    WHEN MATCHED THEN
      UPDATE SET
        views = S.views,
        forwards = S.forwards,
        reactions_count = S.reactions_count,
        publisher = S.publisher,
        destination_urls = S.destination_urls,
        is_sponsored = S.is_sponsored,
        sponsors_raw = S.sponsors_raw,
        sponsorship_evidence = S.sponsorship_evidence,
        raw_data = COALESCE(S.raw_data, T.raw_data),
        updated_at = S.updated_at
    WHEN NOT MATCHED THEN
      INSERT (
        post_id, channel, channel_id, message_id, publisher, post_url,
        published_at, text, views, forwards, reactions_count, media_urls,
        destination_urls, is_sponsored, sponsors_raw, sponsorship_evidence,
        raw_data, loaded_at, updated_at
      )
      VALUES (
        S.post_id, S.channel, S.channel_id, S.message_id, S.publisher, S.post_url,
        S.published_at, S.text, S.views, S.forwards, S.reactions_count, S.media_urls,
        S.destination_urls, S.is_sponsored, S.sponsors_raw, S.sponsorship_evidence,
        S.raw_data, S.loaded_at, S.updated_at
      )
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter(
                "posts",
                bigquery.enums.SqlTypeNames.STRUCT,
                [
                    bigquery.StructQueryParameter(
                        None,
                        bigquery.ScalarQueryParameter("post_id", bigquery.enums.SqlTypeNames.STRING, str(r["post_id"])),
                        bigquery.ScalarQueryParameter("channel", bigquery.enums.SqlTypeNames.STRING, str(r["channel"])),
                        bigquery.ScalarQueryParameter("channel_id", bigquery.enums.SqlTypeNames.STRING, str(r["channel_id"])),
                        bigquery.ScalarQueryParameter("message_id", bigquery.enums.SqlTypeNames.INT64, int(r["message_id"])),
                        bigquery.ScalarQueryParameter("publisher", bigquery.enums.SqlTypeNames.STRING, str(r["publisher"])),
                        bigquery.ScalarQueryParameter("post_url", bigquery.enums.SqlTypeNames.STRING, str(r["post_url"])),
                        bigquery.ScalarQueryParameter("published_at", bigquery.enums.SqlTypeNames.STRING, str(r["published_at"])),
                        bigquery.ScalarQueryParameter("text", bigquery.enums.SqlTypeNames.STRING, str(r["text"])),
                        bigquery.ScalarQueryParameter("views", bigquery.enums.SqlTypeNames.INT64, r["views"]),
                        bigquery.ScalarQueryParameter("forwards", bigquery.enums.SqlTypeNames.INT64, r["forwards"]),
                        bigquery.ScalarQueryParameter("reactions_count", bigquery.enums.SqlTypeNames.INT64, r["reactions_count"]),
                        bigquery.ArrayQueryParameter("media_urls", bigquery.enums.SqlTypeNames.STRING, r["media_urls"]),
                        bigquery.ArrayQueryParameter("destination_urls", bigquery.enums.SqlTypeNames.STRING, r["destination_urls"]),
                        bigquery.ScalarQueryParameter("is_sponsored", "BOOL", bool(r["is_sponsored"])),
                        bigquery.ArrayQueryParameter("sponsors_raw", bigquery.enums.SqlTypeNames.STRING, r["sponsors_raw"]),
                        bigquery.ScalarQueryParameter("sponsorship_evidence", bigquery.enums.SqlTypeNames.STRING, r["sponsorship_evidence"]),
                        bigquery.ScalarQueryParameter("raw_data", bigquery.enums.SqlTypeNames.STRING, r["raw_data"]),
                        bigquery.ScalarQueryParameter("loaded_at", bigquery.enums.SqlTypeNames.STRING, str(r["loaded_at"])),
                        bigquery.ScalarQueryParameter("updated_at", bigquery.enums.SqlTypeNames.STRING, str(r["updated_at"])),
                    )
                    for r in rows
                ],
            )
        ]
    )

    query_job = bq.query(merge_sql, job_config=job_config)
    query_job.result()
    affected = query_job.num_dml_affected_rows or len(posts)
    logger.info(f"Merged {affected} raw Telegram posts into {target_table}.")
    return affected


def fetch_telegram_channel_cursors(
    overlap: int = 15,
    client: Optional[bigquery.Client] = None,
) -> Dict[str, int]:
    """
    Fetches the highest message_id per channel from raw_ingestion.telegram_posts
    and applies an overlap offset to guarantee no dropped messages across missed runs.
    Returns {channel_username: min_id}.
    """
    bq = client or get_bigquery_client(location="US")
    query = f"""
    SELECT LOWER(channel) as channel, MAX(message_id) as last_message_id
    FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
    GROUP BY channel
    """
    cursors: Dict[str, int] = {}
    try:
        for row in bq.query(query).result():
            ch = str(row.channel or "").lower().replace("@", "").strip()
            max_id = int(row.last_message_id or 0)
            cursors[ch] = max(0, max_id - overlap)
    except Exception as e:
        logger.warning(f"Could not fetch telegram channel cursors from BigQuery: {e}")
    return cursors


def log_operation_event(
    event_type: str,
    status: str = "SUCCESS",
    actor: str = "pipeline",
    target_id: Optional[str] = None,
    affected_record_ids: Optional[List[str]] = None,
    details: Optional[Dict[str, Any]] = None,
    client: Optional[bigquery.Client] = None,
) -> None:
    """Logs an operational event to raw_ingestion.operations_log."""
    try:
        bq = client or get_bigquery_client(location="US")
        table = f"`{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_OPERATIONS_LOG_TABLE}`"
        event_id = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        insert_sql = f"""
        INSERT INTO {table}
        (event_id, event_type, actor, status, target_id, affected_record_ids, details_json, timestamp)
        VALUES (@event_id, @event_type, @actor, @status, @target_id, @affected_record_ids, SAFE.PARSE_JSON(@details_json), TIMESTAMP(@timestamp))
        """
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("event_id", "STRING", event_id),
                bigquery.ScalarQueryParameter("event_type", "STRING", event_type),
                bigquery.ScalarQueryParameter("actor", "STRING", actor),
                bigquery.ScalarQueryParameter("status", "STRING", status),
                bigquery.ScalarQueryParameter("target_id", "STRING", target_id or ""),
                bigquery.ArrayQueryParameter("affected_record_ids", "STRING", affected_record_ids or []),
                bigquery.ScalarQueryParameter("details_json", "STRING", json.dumps(details or {}, default=str)),
                bigquery.ScalarQueryParameter("timestamp", "STRING", now_iso),
            ]
        )
        bq.query(insert_sql, job_config=job_config).result()
    except Exception as e:
        logger.warning(f"Could not log operational event to operations_log: {e}")


