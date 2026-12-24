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
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from google.cloud import bigquery

from pipeline import config

logger = logging.getLogger("bim.database")

_CLIENT: Optional[bigquery.Client] = None


def get_bigquery_client(project: Optional[str] = None, location: Optional[str] = None) -> bigquery.Client:
    """Returns unified BigQuery client defaulting to Singapore (asia-southeast1)."""
    global _CLIENT
    loc = location or config.BQ_LOCATION
    if location and location != config.BQ_LOCATION:
        return bigquery.Client(project=project or config.GCP_PROJECT, location=loc)
    if _CLIENT is None:
        _CLIENT = bigquery.Client(project=project or config.GCP_PROJECT, location=loc)
    return _CLIENT


def fetch_dictionary(client: Optional[bigquery.Client] = None) -> pd.DataFrame:
    """Loads authoritative sponsor dictionary from BigQuery."""
    bq = client or get_bigquery_client()
    query = f"""
    SELECT sponsor_id, true_name, primary_industry, aliases, parent_sponsor_id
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

        p_platform = r.get("source_platform") or r.get("platform") or "website"
        if isinstance(p_platform, (list, tuple, set)) and p_platform:
            p_platform = list(p_platform)[0]

        rows_to_insert.append({
            "record_id": str(r.get("record_id")),
            "source_platform": str(p_platform).lower(),
            "content_type": str(r.get("content_type", "article")),
            "publisher": str(r.get("publisher", "")),
            "content_url": str(r.get("content_url") or r.get("url") or ""),
            "title": str(r.get("title") or ""),
            "content_text": str(r.get("content_text") or r.get("content") or ""),
            "published_at": pub_at_str,
            "sponsors_raw": r.get("sponsors_raw") or r.get("raw_sponsors") or [],
            "scraped_at": now_iso,
            "sponsorship_evidence": r.get("sponsorship_evidence"),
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
        sponsors_raw,
        TIMESTAMP(scraped_at) AS scraped_at,
        sponsorship_evidence
      FROM UNNEST(@records)
    ) AS S
    ON T.record_id = S.record_id
    WHEN MATCHED THEN
      UPDATE SET
        sponsors_raw = S.sponsors_raw,
        sponsorship_evidence = COALESCE(S.sponsorship_evidence, T.sponsorship_evidence),
        scraped_at = S.scraped_at
    WHEN NOT MATCHED THEN
      INSERT (
        record_id, source_platform, content_type, publisher, content_url, title,
        content_text, published_at, sponsors_raw,
        scraped_at, review_status,
        sponsorship_evidence
      )
      VALUES (
        S.record_id, S.source_platform, S.content_type, S.publisher, S.content_url, S.title,
        S.content_text, S.published_at, S.sponsors_raw,
        S.scraped_at, 'PENDING',
        S.sponsorship_evidence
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
                        bigquery.ScalarQueryParameter("source_platform", bigquery.enums.SqlTypeNames.STRING, r["source_platform"]),
                        bigquery.ScalarQueryParameter("content_type", bigquery.enums.SqlTypeNames.STRING, r["content_type"]),
                        bigquery.ScalarQueryParameter("publisher", bigquery.enums.SqlTypeNames.STRING, r["publisher"]),
                        bigquery.ScalarQueryParameter("content_url", bigquery.enums.SqlTypeNames.STRING, r["content_url"]),
                        bigquery.ScalarQueryParameter("title", bigquery.enums.SqlTypeNames.STRING, r["title"]),
                        bigquery.ScalarQueryParameter("content_text", bigquery.enums.SqlTypeNames.STRING, r["content_text"]),
                        bigquery.ScalarQueryParameter("published_at", bigquery.enums.SqlTypeNames.STRING, r["published_at"]),
                        bigquery.ArrayQueryParameter("sponsors_raw", bigquery.enums.SqlTypeNames.STRING, r["sponsors_raw"]),
                        bigquery.ScalarQueryParameter("scraped_at", bigquery.enums.SqlTypeNames.STRING, r["scraped_at"]),
                        bigquery.ScalarQueryParameter("sponsorship_evidence", bigquery.enums.SqlTypeNames.STRING, r["sponsorship_evidence"]),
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
                "resolution_status": str(item.get("resolution_status") or ("resolved" if item.get("resolved_sponsor_id") else "pending")),
                "campaign_id": item.get("campaign_id"),
                "package_id": item.get("package_id"),
            })

        all_resolved = all(
            bool(it.get("resolved_sponsor_id")) and str(it.get("resolution_status", "")).lower() != "pending"
            for it in struct_items
        ) if struct_items else False

        records_to_merge.append({
            "record_id": rec_id,
            "all_resolved": all_resolved,
            "classifications": struct_items,
        })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        record_id,
        all_resolved,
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
            TIMESTAMP(c.processed_at) AS processed_at,
            c.campaign_id,
            c.package_id
          FROM UNNEST(classifications) c
        ) AS classifications
      FROM UNNEST(@records)
    ) AS S
    ON T.record_id = S.record_id
    WHEN MATCHED AND NOT (UPPER(COALESCE(T.review_status, '')) = 'COMPLETED') THEN
      UPDATE SET
        classifications = S.classifications,
        review_status = CASE WHEN S.all_resolved THEN 'COMPLETED' ELSE 'PENDING' END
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
                        bigquery.ScalarQueryParameter("all_resolved", "BOOL", r["all_resolved"]),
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
                                    bigquery.ScalarQueryParameter("campaign_id", bigquery.enums.SqlTypeNames.STRING, c.get("campaign_id")),
                                    bigquery.ScalarQueryParameter("package_id", bigquery.enums.SqlTypeNames.STRING, c.get("package_id")),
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

    bq = client or get_bigquery_client()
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
        ch = str(ch).lower().replace("@", "").strip() if ch else "unknown"
        mid = int(mid) if mid is not None else 0
        rec_id = obs.get("record_id") or f"metrics_{ch}_{mid}_{obs.get('checkpoint', '1h')}"
        post_id = f"tg_{ch}_{mid}"

        formatted_obs.append({
            "record_id": rec_id,
            "post_id": str(post_id),
            "channel": str(ch),
            "message_id": mid,
            "checkpoint": str(obs.get("checkpoint") or obs.get("checkpoint_interval") or "1h"),
            "captured_at": str(obs.get("captured_at") or datetime.now(timezone.utc).isoformat()),
            "post_age_seconds": obs.get("post_age_seconds"),
            "views": obs.get("views"),
            "forwards": obs.get("forwards"),
            "reactions": obs.get("reactions"),
            "status": str(obs.get("status") or obs.get("checkpoint_status") or "captured"),
            "reaction_breakdown": obs.get("reaction_breakdown") or [],
        })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        record_id,
        post_id,
        channel,
        message_id,
        checkpoint,
        TIMESTAMP(captured_at) AS captured_at,
        post_age_seconds,
        views,
        forwards,
        reactions,
        status,
        ARRAY(
          SELECT AS STRUCT
            CAST(rb.emoji AS STRING) AS emoji,
            CAST(rb.count AS INT64) AS count
          FROM UNNEST(reaction_breakdown) rb
        ) AS reaction_breakdown
      FROM UNNEST(@observations)
    ) AS S
    ON T.channel = S.channel AND T.message_id = S.message_id AND T.checkpoint = S.checkpoint
    WHEN MATCHED THEN
      UPDATE SET
        post_id = S.post_id,
        views = S.views,
        forwards = S.forwards,
        reactions = S.reactions,
        status = S.status,
        captured_at = S.captured_at,
        post_age_seconds = S.post_age_seconds,
        reaction_breakdown = S.reaction_breakdown
    WHEN NOT MATCHED THEN
      INSERT (
        record_id, post_id, channel, message_id, checkpoint,
        captured_at, post_age_seconds, views, forwards, reactions, status, reaction_breakdown
      )
      VALUES (
        S.record_id, S.post_id, S.channel, S.message_id, S.checkpoint,
        S.captured_at, S.post_age_seconds, S.views, S.forwards, S.reactions, S.status, S.reaction_breakdown
      )
    """

    reaction_breakdown_type = bigquery.StructQueryParameterType(
        bigquery.ScalarQueryParameterType(bigquery.enums.SqlTypeNames.STRING, name="emoji"),
        bigquery.ScalarQueryParameterType(bigquery.enums.SqlTypeNames.INT64, name="count"),
    )

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter(
                "observations",
                bigquery.enums.SqlTypeNames.STRUCT,
                [
                    bigquery.StructQueryParameter(
                        None,
                        bigquery.ScalarQueryParameter("record_id", bigquery.enums.SqlTypeNames.STRING, str(o["record_id"])),
                        bigquery.ScalarQueryParameter("post_id", bigquery.enums.SqlTypeNames.STRING, str(o["post_id"])),
                        bigquery.ScalarQueryParameter("channel", bigquery.enums.SqlTypeNames.STRING, str(o["channel"])),
                        bigquery.ScalarQueryParameter("message_id", bigquery.enums.SqlTypeNames.INT64, int(o["message_id"])),
                        bigquery.ScalarQueryParameter("checkpoint", bigquery.enums.SqlTypeNames.STRING, str(o["checkpoint"])),
                        bigquery.ScalarQueryParameter("captured_at", bigquery.enums.SqlTypeNames.STRING, str(o["captured_at"])),
                        bigquery.ScalarQueryParameter("post_age_seconds", bigquery.enums.SqlTypeNames.INT64, o["post_age_seconds"]),
                        bigquery.ScalarQueryParameter("views", bigquery.enums.SqlTypeNames.INT64, o["views"]),
                        bigquery.ScalarQueryParameter("forwards", bigquery.enums.SqlTypeNames.INT64, o["forwards"]),
                        bigquery.ScalarQueryParameter("reactions", bigquery.enums.SqlTypeNames.INT64, o["reactions"]),
                        bigquery.ScalarQueryParameter("status", bigquery.enums.SqlTypeNames.STRING, str(o["status"])),
                        bigquery.ArrayQueryParameter(
                            "reaction_breakdown",
                            reaction_breakdown_type,
                            [
                                bigquery.StructQueryParameter(
                                    None,
                                    bigquery.ScalarQueryParameter("emoji", bigquery.enums.SqlTypeNames.STRING, str(rb.get("emoji", ""))),
                                    bigquery.ScalarQueryParameter("count", bigquery.enums.SqlTypeNames.INT64, int(rb.get("count", 0))),
                                )
                                for rb in o.get("reaction_breakdown", [])
                            ]
                        ),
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
    """Retrieves sponsored content records lacking active completed classification."""
    bq = client or get_bigquery_client(location="asia-southeast1")
    query = f"""
    SELECT s.record_id, s.publisher, s.source_platform, s.title, s.content_text,
           s.content_url, s.sponsors_raw, s.published_at, s.sponsorship_evidence
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    WHERE (UPPER(COALESCE(s.review_status, '')) = 'PENDING' OR ARRAY_LENGTH(s.classifications) = 0)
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
    bq = client or get_bigquery_client()
    posts_by_id: Dict[str, Dict[str, Any]] = {}

    # 1. Confirmed and unresolved sponsored posts in branded_content.sponsors
    try:
        query = f"""
        SELECT s.record_id, s.publisher, s.content_url, s.published_at
        FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
        WHERE s.source_platform = 'telegram'
          AND s.published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 49 HOUR)
          AND s.deleted_at IS NULL
        """
        for r in bq.query(query).result():
            p = dict(r)
            url = str(p.get("content_url") or "")
            m = re.search(r"t\.me/([^/]+)/(\d+)", url)
            if m:
                p["channel"] = m.group(1).lower().replace("@", "").strip()
                p["message_id"] = int(m.group(2))
            key = str(p.get("record_id") or "")
            if key:
                posts_by_id[key] = p
    except Exception as e:
        logger.warning(f"Could not query branded_content.sponsors for due metrics: {e}")

    # 2. Potentially sponsored and newly ingested posts from raw_ingestion.telegram_posts
    try:
        raw_q = f"""
        SELECT post_id, channel, message_id, publisher, post_url, published_at
        FROM `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`
        WHERE published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 49 HOUR)
          AND is_sponsored = TRUE
        """
        for r in bq.query(raw_q).result():
            nid = f"{r.channel}:{r.message_id}"
            pid = str(r.post_id)
            matched = posts_by_id.get(nid) or posts_by_id.get(pid)
            if not matched:
                posts_by_id[nid] = {
                    "record_id": pid,
                    "publisher": r.publisher,
                    "channel": r.channel,
                    "message_id": r.message_id,
                    "native_url": r.post_url,
                    "content_url": r.post_url,
                    "published_at": r.published_at,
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

    bq = client or get_bigquery_client()
    target_table = f"`{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}`"

    now_iso = datetime.now(timezone.utc).isoformat()
    rows = []
    baseline_obs = []

    for p in posts:
        ch = str(p.get("channel") or "").lower().replace("@", "").strip()
        mid = int(p.get("message_id") or 0)
        post_id = f"tg_{ch}_{mid}"
        pub = config.normalize_publisher(config.CONFIGURED_TELEGRAM_CHANNELS.get(ch, ch)) or ch

        rows.append({
            "post_id": post_id,
            "channel": ch,
            "message_id": mid,
            "publisher": pub,
            "post_url": p.get("post_url") or f"https://t.me/{ch}/{mid}",
            "published_at": str(p.get("published_at")),
            "text": str(p.get("text") or ""),
            "media_urls": p.get("media_urls") or [],
            "destination_urls": p.get("destination_urls") or [],
            "is_sponsored": bool(p.get("is_sponsored", False)),
            "sponsors_raw": p.get("sponsors_raw") or [],
            "sponsorship_evidence": p.get("sponsorship_evidence"),
            "linked_article_ids": p.get("linked_article_ids") or [],
            "loaded_at": now_iso,
            "updated_at": now_iso,
        })

        v = p.get("views")
        f = p.get("forwards")
        r = p.get("reactions") if p.get("reactions") is not None else p.get("reactions_count")
        if bool(p.get("is_sponsored", False)) and (v is not None or f is not None or r is not None):
            baseline_obs.append({
                "record_id": f"metrics_{ch}_{mid}_baseline",
                "post_id": post_id,
                "channel": ch,
                "message_id": mid,
                "checkpoint": "baseline",
                "captured_at": now_iso,
                "post_age_seconds": 0,
                "views": v,
                "forwards": f,
                "reactions": r,
                "status": "captured",
                "reaction_breakdown": [],
            })

    merge_sql = f"""
    MERGE INTO {target_table} AS T
    USING (
      SELECT
        post_id, channel, message_id, publisher, post_url,
        TIMESTAMP(published_at) AS published_at, text, media_urls, destination_urls, is_sponsored,
        sponsors_raw, sponsorship_evidence, linked_article_ids,
        TIMESTAMP(loaded_at) AS loaded_at,
        TIMESTAMP(updated_at) AS updated_at
      FROM UNNEST(@posts)
    ) AS S
    ON T.post_id = S.post_id
    WHEN MATCHED THEN
      UPDATE SET
        publisher = S.publisher,
        destination_urls = S.destination_urls,
        is_sponsored = S.is_sponsored,
        sponsors_raw = S.sponsors_raw,
        sponsorship_evidence = S.sponsorship_evidence,
        linked_article_ids = CASE WHEN ARRAY_LENGTH(S.linked_article_ids) > 0 THEN S.linked_article_ids ELSE T.linked_article_ids END,
        updated_at = S.updated_at
    WHEN NOT MATCHED THEN
      INSERT (
        post_id, channel, message_id, publisher, post_url,
        published_at, text, media_urls,
        destination_urls, is_sponsored, sponsors_raw, sponsorship_evidence,
        linked_article_ids, loaded_at, updated_at
      )
      VALUES (
        S.post_id, S.channel, S.message_id, S.publisher, S.post_url,
        S.published_at, S.text, S.media_urls,
        S.destination_urls, S.is_sponsored, S.sponsors_raw, S.sponsorship_evidence,
        S.linked_article_ids, S.loaded_at, S.updated_at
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
                        bigquery.ScalarQueryParameter("message_id", bigquery.enums.SqlTypeNames.INT64, int(r["message_id"])),
                        bigquery.ScalarQueryParameter("publisher", bigquery.enums.SqlTypeNames.STRING, str(r["publisher"])),
                        bigquery.ScalarQueryParameter("post_url", bigquery.enums.SqlTypeNames.STRING, str(r["post_url"])),
                        bigquery.ScalarQueryParameter("published_at", bigquery.enums.SqlTypeNames.STRING, str(r["published_at"])),
                        bigquery.ScalarQueryParameter("text", bigquery.enums.SqlTypeNames.STRING, str(r["text"])),
                        bigquery.ArrayQueryParameter("media_urls", bigquery.enums.SqlTypeNames.STRING, r["media_urls"]),
                        bigquery.ArrayQueryParameter("destination_urls", bigquery.enums.SqlTypeNames.STRING, r["destination_urls"]),
                        bigquery.ScalarQueryParameter("is_sponsored", "BOOL", bool(r["is_sponsored"])),
                        bigquery.ArrayQueryParameter("sponsors_raw", bigquery.enums.SqlTypeNames.STRING, r["sponsors_raw"]),
                        bigquery.ScalarQueryParameter("sponsorship_evidence", bigquery.enums.SqlTypeNames.STRING, r["sponsorship_evidence"]),
                        bigquery.ArrayQueryParameter("linked_article_ids", bigquery.enums.SqlTypeNames.STRING, r["linked_article_ids"]),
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

    if baseline_obs:
        try:
            merge_metrics(baseline_obs, client=bq)
        except Exception as me:
            logger.warning(f"Could not merge baseline metrics for telegram posts: {me}")

    return affected


def reconcile_telegram_article_links(
    client: Optional[bigquery.Client] = None,
) -> int:
    """
    Reconciles Telegram posts with matching website advertorial placements in branded_content.sponsors
    based on matching destination URLs. Keeps article relationships exclusively in telegram_posts.linked_article_ids.
    """
    bq = client or get_bigquery_client()
    update_sql = f"""
    UPDATE `{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{config.BQ_TELEGRAM_POSTS_TABLE}` p
    SET linked_article_ids = ARRAY(
      SELECT DISTINCT s.record_id
      FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
      WHERE s.source_platform = 'website'
        AND s.content_url IN UNNEST(p.destination_urls)
    ),
    updated_at = CURRENT_TIMESTAMP()
    WHERE ARRAY_LENGTH(p.destination_urls) > 0
      AND EXISTS (
        SELECT 1
        FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
        WHERE s.source_platform = 'website'
          AND s.content_url IN UNNEST(p.destination_urls)
          AND NOT s.record_id IN UNNEST(p.linked_article_ids)
      )
    """
    try:
        job = bq.query(update_sql)
        job.result()
        affected = job.num_dml_affected_rows or 0
        if affected > 0:
            logger.info(f"Reconciled {affected} Telegram posts with linked website article IDs.")
        return affected
    except Exception as e:
        logger.warning(f"Telegram article link reconciliation skipped or failed: {e}")
        return 0


def fetch_telegram_channel_cursors(
    overlap: int = 15,
    client: Optional[bigquery.Client] = None,
) -> Dict[str, int]:
    """
    Fetches the highest message_id per channel from raw_ingestion.telegram_posts
    and applies an overlap offset to guarantee no dropped messages across missed runs.
    Returns {channel_username: min_id}.
    """
    bq = client or get_bigquery_client()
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
        bq = client or get_bigquery_client()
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


