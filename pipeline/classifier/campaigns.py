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
import re
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Set, Tuple

from pipeline import config
from pipeline.database import get_bigquery_client

logger = logging.getLogger("bim.campaigns")


def _extract_campaign_evidence(r: Dict[str, Any]) -> Tuple[Set[str], Set[str]]:
    """
    Extracts significant campaign tokens (promotional keywords, UTM tags, destination paths)
    from a placement record. Returns (keywords, campaign_urls).
    """
    tokens: Set[str] = set()
    campaign_urls: Set[str] = set()

    url = str(r.get("content_url") or r.get("native_url") or "")
    if url:
        try:
            p = urllib.parse.urlsplit(url)
            q = urllib.parse.parse_qs(p.query)
            for utm in q.get("utm_campaign", []):
                if len(utm) > 2:
                    tokens.add(f"utm_{utm.lower()}")
            # Normalized path
            clean_path = f"{p.netloc.lower().replace('www.', '')}{p.path.rstrip('/')}"
            if len(clean_path) > 10:
                campaign_urls.add(clean_path)
        except Exception:
            pass

    title = str(r.get("title") or "").lower()
    stopwords = {
        "this", "that", "with", "from", "your", "have", "more", "what", "when",
        "here", "their", "will", "about", "find", "were", "been", "into", "over",
        "post", "article", "sponsored", "advertorial", "singapore", "singaporeans"
    }
    for word in re.findall(r"[a-z0-9]{4,}", title):
        if word not in stopwords:
            tokens.add(word)

    return tokens, campaign_urls


def _has_campaign_evidence(r1: Dict[str, Any], r2: Dict[str, Any]) -> bool:
    """
    Evaluates whether two placements from the same advertiser share sufficient evidence
    of a common promotional initiative (matching campaign tokens, URLs, or topics).
    """
    toks1, urls1 = _extract_campaign_evidence(r1)
    toks2, urls2 = _extract_campaign_evidence(r2)

    # 1. Exact common destination path or UTM campaign tag
    if urls1.intersection(urls2):
        return True
    utm1 = {t for t in toks1 if t.startswith("utm_")}
    utm2 = {t for t in toks2 if t.startswith("utm_")}
    if utm1 and utm2 and utm1.intersection(utm2):
        return True

    # 2. Shared significant campaign keywords in title (at least 2 matching distinctive words)
    common_keywords = toks1.intersection(toks2)
    if len(common_keywords) >= 2:
        return True

    return False


def cluster_campaigns_and_packages(
    records: List[Dict[str, Any]],
    window_days: int = 14,
) -> List[Dict[str, Any]]:
    """
    Assigns campaign_id and package_id to sponsored placements based on common advertiser
    AND explicit promotional campaign evidence. Placements without campaign evidence remain standalone.
    """
    if not records:
        return []

    # Sort records chronologically
    sorted_recs = sorted(
        records,
        key=lambda r: str(r.get("published_at") or ""),
    )

    # Group by resolved sponsor (from sponsors table) or fallback to sponsors_raw
    sponsor_groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in sorted_recs:
        sp = r.get("resolved_sponsor") or (r.get("sponsors_raw")[0] if r.get("sponsors_raw") else None)
        sp_key = str(sp).strip().lower() if sp else "unknown"
        if sp_key not in sponsor_groups:
            sponsor_groups[sp_key] = []
        sponsor_groups[sp_key].append(r)

    updated_records = []

    for sp_key, group in sponsor_groups.items():
        if sp_key == "unknown" or len(group) < 2:
            # Single or unknown placements remain standalone
            for r in group:
                r["campaign_id"] = None
                r["package_id"] = None
                updated_records.append(r)
            continue

        # Group placements within window_days that share genuine campaign evidence
        assigned_campaigns: Dict[str, str] = {} # record_id -> camp_id
        assigned_packages: Dict[str, str] = {} # record_id -> pkg_id

        # Cluster connected components based on pairwise campaign evidence
        n = len(group)
        parent = list(range(n))

        def find(i: int) -> int:
            if parent[i] == i:
                return i
            parent[i] = find(parent[i])
            return parent[i]

        def union(i: int, j: int):
            root_i = find(i)
            root_j = find(j)
            if root_i != root_j:
                parent[root_i] = root_j

        for i in range(n):
            for j in range(i + 1, n):
                r1 = group[i]
                r2 = group[j]
                dt1 = r1.get("published_at")
                dt2 = r2.get("published_at")
                if isinstance(dt1, str):
                    try: dt1 = datetime.fromisoformat(dt1.replace("Z", "+00:00"))
                    except Exception: dt1 = None
                if isinstance(dt2, str):
                    try: dt2 = datetime.fromisoformat(dt2.replace("Z", "+00:00"))
                    except Exception: dt2 = None

                # Check temporal window
                if dt1 and dt2 and abs((dt2 - dt1).days) <= window_days:
                    if _has_campaign_evidence(r1, r2):
                        union(i, j)

        # Build clusters
        clusters: Dict[int, List[Dict[str, Any]]] = {}
        for i in range(n):
            root = find(i)
            if root not in clusters:
                clusters[root] = []
            clusters[root].append(group[i])

        for root, cluster_recs in clusters.items():
            if len(cluster_recs) >= 2:
                # Genuine campaign confirmed
                earliest_dt = cluster_recs[0].get("published_at") or "unknown"
                camp_raw = f"{sp_key}:{earliest_dt}"
                camp_id = f"camp_{hashlib.sha256(camp_raw.encode()).hexdigest()[:12]}"

                # Detect publisher packages within this campaign
                pub_recs: Dict[str, List[Dict[str, Any]]] = {}
                for cr in cluster_recs:
                    cr["campaign_id"] = camp_id
                    pub = str(cr.get("publisher") or "unknown").lower()
                    if pub not in pub_recs:
                        pub_recs[pub] = []
                    pub_recs[pub].append(cr)

                for pub, p_list in pub_recs.items():
                    # Sort placements chronologically and partition into strict 72-hour windows
                    def get_dt(rec):
                        d = rec.get("published_at")
                        if isinstance(d, str):
                            try:
                                return datetime.fromisoformat(d.replace("Z", "+00:00"))
                            except Exception:
                                pass
                        return d

                    valid_plist = [pr for pr in p_list if get_dt(pr) is not None]
                    invalid_plist = [pr for pr in p_list if get_dt(pr) is None]
                    for pr in invalid_plist:
                        pr["package_id"] = None

                    valid_plist.sort(key=get_dt)

                    pkg_batches: List[List[Dict[str, Any]]] = []
                    curr_batch: List[Dict[str, Any]] = []
                    curr_start: Optional[datetime] = None

                    for pr in valid_plist:
                        p_dt = get_dt(pr)
                        if not curr_batch:
                            curr_batch = [pr]
                            curr_start = p_dt
                        else:
                            # Strict 72-hour maximum span from start of package
                            if (p_dt - curr_start).total_seconds() <= 72 * 3600:
                                curr_batch.append(pr)
                            else:
                                pkg_batches.append(curr_batch)
                                curr_batch = [pr]
                                curr_start = p_dt
                    if curr_batch:
                        pkg_batches.append(curr_batch)

                    for batch in pkg_batches:
                        if len(batch) >= 2:
                            batch_start_str = str(batch[0].get("published_at") or "unknown")
                            pkg_raw = f"{pub}:{camp_id}:{batch_start_str}"
                            pkg_id = f"pkg_{hashlib.sha256(pkg_raw.encode()).hexdigest()[:12]}"
                            for pr in batch:
                                pr["package_id"] = pkg_id
                        else:
                            for pr in batch:
                                pr["package_id"] = None

                updated_records.extend(cluster_recs)
            else:
                # Standalone placement without common campaign evidence
                for cr in cluster_recs:
                    cr["campaign_id"] = None
                    cr["package_id"] = None
                    updated_records.append(cr)

    return updated_records


def run_campaign_clustering(save: bool = True, lookback_days: int = 400) -> int:
    """
    Fetches recent sponsored placements, calculates campaign and package clusters,
    and updates BigQuery table's nested classifications STRUCT at the (record_id, output_id) level,
    supporting independent campaigns and packages for multi-sponsor placements.
    """
    bq = get_bigquery_client(location="asia-southeast1")
    query = f"""
    SELECT s.record_id, s.publisher, s.source_platform, s.content_type, s.content_url,
           s.title, s.published_at, s.sponsors_raw,
           c.output_id,
           COALESCE(c.resolved_sponsor_id, c.normalized_sponsor, (SELECT val FROM UNNEST(s.sponsors_raw) val LIMIT 1)) AS resolved_sponsor
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    LEFT JOIN UNNEST(s.classifications) c
    WHERE s.published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {lookback_days} DAY)
      AND s.deleted_at IS NULL
    ORDER BY s.published_at
    """
    rows = [dict(r) for r in bq.query(query).result()]
    if not rows:
        logger.info("No records found for campaign clustering.")
        return 0

    clustered = cluster_campaigns_and_packages(rows)
    logger.info(f"Clustered {len(clustered)} placement entities into campaign flights and publisher packages.")

    if save and clustered:
        # Deduplicate by (record_id, output_id) to support multi-sponsor placements
        deduped = list({(r["record_id"], str(r.get("output_id") or "")): r for r in clustered if r.get("output_id")}.values())
        if deduped:
            update_sql = f"""
            UPDATE `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` AS T
            SET classifications = ARRAY(
              SELECT AS STRUCT
                c.output_id,
                c.resolved_sponsor_id,
                c.normalized_sponsor,
                c.final_industry,
                c.confidence_score,
                c.review_flag,
                c.method,
                c.resolution_status,
                c.processed_at,
                IF(
                  EXISTS(SELECT 1 FROM UNNEST(@records) S WHERE S.record_id = T.record_id AND S.output_id = c.output_id),
                  (SELECT S.campaign_id FROM UNNEST(@records) S WHERE S.record_id = T.record_id AND S.output_id = c.output_id LIMIT 1),
                  c.campaign_id
                ) AS campaign_id,
                IF(
                  EXISTS(SELECT 1 FROM UNNEST(@records) S WHERE S.record_id = T.record_id AND S.output_id = c.output_id),
                  (SELECT S.package_id FROM UNNEST(@records) S WHERE S.record_id = T.record_id AND S.output_id = c.output_id LIMIT 1),
                  c.package_id
                ) AS package_id
              FROM UNNEST(T.classifications) c
            )
            WHERE T.record_id IN (SELECT DISTINCT record_id FROM UNNEST(@records))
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
                                bigquery.ScalarQueryParameter("output_id", bigquery.enums.SqlTypeNames.STRING, str(r.get("output_id") or "")),
                                bigquery.ScalarQueryParameter("campaign_id", bigquery.enums.SqlTypeNames.STRING, r.get("campaign_id")),
                                bigquery.ScalarQueryParameter("package_id", bigquery.enums.SqlTypeNames.STRING, r.get("package_id")),
                            )
                            for r in deduped
                        ],
                    )
                ]
            )
            job = bq.query(update_sql, job_config=job_config)
            job.result()
            logger.info(f"Updated multi-sponsor campaign/package clusters for {len(deduped)} entities in BigQuery.")

    return len(clustered)
