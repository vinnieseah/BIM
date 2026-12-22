"""
BIM V3.0 Campaign and Commercial Package Clustering Engine.

Detects, clusters, and links multi-placement advertising campaigns and multi-channel publisher packages:
- campaign_id: Deterministic cluster ID grouping placements from the same canonical sponsor within a rolling 14-day window.
- package_id: Commercial advertising package ID grouping cross-channel placements (e.g. Website article + Telegram post)
  sold by the same publisher to a sponsor around the same campaign flight dates.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pipeline import config
from pipeline.database import get_bigquery_client

logger = logging.getLogger("bim.campaigns")


def cluster_campaigns_and_packages(
    records: List[Dict[str, Any]],
    window_days: int = 14,
) -> List[Dict[str, Any]]:
    """
    Assigns campaign_id and package_id to sponsored placements.
    Returns list of records with updated campaign_id and package_id fields.
    """
    if not records:
        return []

    # Sort records chronologically
    sorted_recs = sorted(
        records,
        key=lambda r: str(r.get("published_at") or ""),
    )

    # Group by sponsor for campaigns
    sponsor_groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in sorted_recs:
        sponsors = r.get("sponsors_raw") or []
        sp_key = str(sponsors[0]).strip().lower() if sponsors else "unknown"
        if sp_key not in sponsor_groups:
            sponsor_groups[sp_key] = []
        sponsor_groups[sp_key].append(r)

    updated_records = []

    for sp_key, group in sponsor_groups.items():
        if sp_key == "unknown":
            for r in group:
                r["campaign_id"] = None
                r["package_id"] = None
                updated_records.append(r)
            continue

        # Cluster into flights within window_days
        flights: List[List[Dict[str, Any]]] = []
        cur_flight: List[Dict[str, Any]] = []
        flight_start: Optional[datetime] = None

        for r in group:
            pub_at = r.get("published_at")
            if isinstance(pub_at, str):
                try:
                    dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00"))
                except Exception:
                    dt = None
            elif isinstance(pub_at, datetime):
                dt = pub_at
            else:
                dt = None

            if not flight_start or not dt or (dt - flight_start).days > window_days:
                if cur_flight:
                    flights.append(cur_flight)
                cur_flight = [r]
                flight_start = dt
            else:
                cur_flight.append(r)

        if cur_flight:
            flights.append(cur_flight)

        for flight in flights:
            earliest_dt = flight[0].get("published_at") or "unknown"
            camp_raw = f"{sp_key}:{earliest_dt}"
            camp_id = f"camp_{hashlib.sha256(camp_raw.encode()).hexdigest()[:12]}"

            # Detect publisher packages within this flight (same publisher, multiple formats/platforms)
            pub_subgroups: Dict[str, List[Dict[str, Any]]] = {}
            for r in flight:
                r["campaign_id"] = camp_id
                pub = str(r.get("publisher") or "unknown").lower()
                if pub not in pub_subgroups:
                    pub_subgroups[pub] = []
                pub_subgroups[pub].append(r)

            for pub, p_recs in pub_subgroups.items():
                platforms = set()
                for pr in p_recs:
                    src_p = pr.get("source_platform") or ["website"]
                    for p in src_p:
                        platforms.add(p.lower())

                if len(platforms) > 1 or len(p_recs) > 1:
                    pkg_raw = f"{pub}:{sp_key}:{earliest_dt}"
                    pkg_id = f"pkg_{hashlib.sha256(pkg_raw.encode()).hexdigest()[:12]}"
                    for pr in p_recs:
                        pr["package_id"] = pkg_id
                else:
                    for pr in p_recs:
                        pr["package_id"] = None

            updated_records.extend(flight)

    return updated_records


def run_campaign_clustering(save: bool = True, lookback_days: int = 30) -> int:
    """
    Fetches recent sponsored placements, calculates campaign and package clusters,
    and updates BigQuery table.
    """
    bq = get_bigquery_client()
    query = f"""
    SELECT record_id, publisher, source_platform, content_type, content_url,
           title, published_at, sponsors_raw, campaign_id, package_id
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}`
    WHERE published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {lookback_days} DAY)
      AND deleted_at IS NULL
    ORDER BY published_at
    """
    rows = [dict(r) for r in bq.query(query).result()]
    if not rows:
        logger.info("No records found for campaign clustering.")
        return 0

    clustered = cluster_campaigns_and_packages(rows)
    logger.info(f"Clustered {len(clustered)} records into campaign flights and publisher packages.")

    if save and clustered:
        # Update BigQuery table
        update_sql = f"""
        UPDATE `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` AS T
        SET
          campaign_id = S.campaign_id,
          package_id = S.package_id
        FROM UNNEST(@records) AS S
        WHERE T.record_id = S.record_id
        """
        from google.cloud import bigquery
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ArrayQueryParameter(
                    "records",
                    bigquery.enums.SqlTypeNames.STRUCT,
                    [
                        bigquery.StructQueryParameter(
                            None,
                            bigquery.ScalarQueryParameter("record_id", bigquery.enums.SqlTypeNames.STRING, r["record_id"]),
                            bigquery.ScalarQueryParameter("campaign_id", bigquery.enums.SqlTypeNames.STRING, r["campaign_id"]),
                            bigquery.ScalarQueryParameter("package_id", bigquery.enums.SqlTypeNames.STRING, r["package_id"]),
                        )
                        for r in clustered
                    ],
                )
            ]
        )
        job = bq.query(update_sql, job_config=job_config)
        job.result()
        logger.info(f"Updated campaign/package clusters for {len(clustered)} records in BigQuery.")

    return len(clustered)
