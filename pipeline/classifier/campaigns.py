"""
BIM V3.0 Campaign and Commercial Package Clustering Engine.

Detects, clusters, and links multi-placement advertising campaigns and multi-channel publisher packages:
- campaign_id: Deterministic cluster ID grouping placements from the same canonical sponsor within a rolling 14-day window (capped to prevent transitive date chaining).
- package_id: Commercial advertising package ID grouping cross-channel placements (e.g. Website article + Telegram post)
  distributed by the same publisher for a sponsor around the same campaign flight dates.
"""
from __future__ import annotations

import hashlib
import logging
import re
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from pipeline import config
from pipeline.database import get_bigquery_client

logger = logging.getLogger("bim.campaigns")

UNRESOLVED_IDENTIFIERS = {"unknown", "none", "null", "unresolved", "", "n/a"}


def _extract_campaign_evidence(r: Dict[str, Any]) -> Tuple[Set[str], Set[str]]:
    """
    Extracts significant campaign tokens (promotional keywords, UTM tags, destination paths)
    from a placement record. Returns (keywords, campaign_urls).
    """
    tokens: Set[str] = set()
    campaign_urls: Set[str] = set()

    url = str(r.get("content_url") or "")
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

    # Extract tokens from title and content
    title = str(r.get("title") or "").lower()
    stopwords = {
        "this", "that", "with", "from", "your", "have", "more", "what", "when",
        "here", "their", "will", "about", "find", "were", "been", "into", "over",
        "post", "article", "sponsored", "advertorial", "singapore", "singaporeans",
        "sale", "deals", "from", "only", "days", "exclusive", "first", "share"
    }
    for word in re.findall(r"[a-z0-9]{4,}", title):
        if word not in stopwords:
            tokens.add(word)

    return tokens, campaign_urls


def _has_campaign_evidence(r1: Dict[str, Any], r2: Dict[str, Any]) -> bool:
    """
    Evaluates whether two placements from the same advertiser share sufficient evidence
    of a common promotional initiative (matching campaign tokens, URLs, linked articles, or topics).
    """
    # 1. Direct Website-Telegram article relationship link
    linked1 = set(r1.get("linked_article_ids") or [])
    linked2 = set(r2.get("linked_article_ids") or [])
    rec1 = r1.get("record_id")
    rec2 = r2.get("record_id")
    if (rec1 and rec1 in linked2) or (rec2 and rec2 in linked1):
        return True

    toks1, urls1 = _extract_campaign_evidence(r1)
    toks2, urls2 = _extract_campaign_evidence(r2)

    # 2. Exact common destination path or UTM campaign tag
    if urls1.intersection(urls2):
        return True
    utm1 = {t for t in toks1 if t.startswith("utm_")}
    utm2 = {t for t in toks2 if t.startswith("utm_")}
    if utm1 and utm2 and utm1.intersection(utm2):
        return True

    # 3. Shared significant campaign keywords in title (at least 2 matching distinctive words)
    common_keywords = toks1.intersection(toks2)
    if len(common_keywords) >= 2:
        return True

    # 4. Same publisher and same calendar date or adjacent day with at least 1 keyword
    dt1 = _parse_dt(r1.get("published_at"))
    dt2 = _parse_dt(r2.get("published_at"))
    pub1 = str(r1.get("publisher") or "").lower()
    pub2 = str(r2.get("publisher") or "").lower()
    if pub1 and pub1 == pub2 and dt1 and dt2 and abs((dt2 - dt1).days) <= 1:
        if len(common_keywords) >= 1:
            return True

    return False


def _parse_dt(val: Any) -> Optional[datetime]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    try:
        s = str(val).replace("Z", "+00:00")
        return datetime.fromisoformat(s)
    except Exception:
        return None


def cluster_campaigns_and_packages(
    records: List[Dict[str, Any]],
    window_days: int = 14,
    max_flight_days: int = 21,
) -> List[Dict[str, Any]]:
    """
    Assigns campaign_id and package_id to sponsored placements based on common advertiser
    AND explicit promotional campaign evidence, strictly bounded by max_flight_days
    to prevent transitive date chaining into unreasonably long campaigns.
    """
    if not records:
        return []

    # Sort records chronologically
    sorted_recs = sorted(
        records,
        key=lambda r: str(r.get("published_at") or ""),
    )

    # Group by resolved sponsor
    sponsor_groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in sorted_recs:
        sp = r.get("resolved_sponsor") or (r.get("sponsors_raw")[0] if r.get("sponsors_raw") else None)
        sp_key = str(sp).strip().lower() if sp else "unknown"
        if sp_key not in sponsor_groups:
            sponsor_groups[sp_key] = []
        sponsor_groups[sp_key].append(r)

    updated_records = []

    for sp_key, group in sponsor_groups.items():
        if sp_key in UNRESOLVED_IDENTIFIERS or len(group) < 2:
            for r in group:
                r["campaign_id"] = None
                r["package_id"] = None
                updated_records.append(r)
            continue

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
                dt1 = _parse_dt(r1.get("published_at"))
                dt2 = _parse_dt(r2.get("published_at"))

                # Check temporal proximity window
                if dt1 and dt2 and abs((dt2 - dt1).days) <= window_days:
                    if _has_campaign_evidence(r1, r2):
                        union(i, j)

        # Build initial clusters
        raw_clusters: Dict[int, List[Dict[str, Any]]] = {}
        for i in range(n):
            root = find(i)
            if root not in raw_clusters:
                raw_clusters[root] = []
            raw_clusters[root].append(group[i])

        # Enforce max_flight_days to prevent transitive date chaining
        split_clusters: List[List[Dict[str, Any]]] = []
        for root, cluster_recs in raw_clusters.items():
            if len(cluster_recs) <= 1:
                split_clusters.append(cluster_recs)
                continue

            # Sort chronologically
            cluster_recs.sort(key=lambda r: str(r.get("published_at") or ""))
            sub_clusters: List[List[Dict[str, Any]]] = []
            current_flight: List[Dict[str, Any]] = [cluster_recs[0]]

            for k in range(1, len(cluster_recs)):
                cand = cluster_recs[k]
                flight_start = _parse_dt(current_flight[0].get("published_at"))
                cand_dt = _parse_dt(cand.get("published_at"))
                if flight_start and cand_dt and (cand_dt - flight_start).days <= max_flight_days:
                    current_flight.append(cand)
                else:
                    sub_clusters.append(current_flight)
                    current_flight = [cand]
            if current_flight:
                sub_clusters.append(current_flight)

            split_clusters.extend(sub_clusters)

        # Process final clusters
        for cluster_recs in split_clusters:
            if len(cluster_recs) >= 2:
                # Genuine campaign flight confirmed
                earliest_dt = str(cluster_recs[0].get("published_at") or "unknown")[:10]
                camp_raw = f"{sp_key}:{earliest_dt}"
                camp_id = f"camp_{hashlib.sha256(camp_raw.encode()).hexdigest()[:12]}"

                # Detect publisher packages within this campaign flight
                pub_recs: Dict[str, List[Dict[str, Any]]] = {}
                for cr in cluster_recs:
                    cr["campaign_id"] = camp_id
                    pub = str(cr.get("publisher") or "unknown").lower()
                    if pub not in pub_recs:
                        pub_recs[pub] = []
                    pub_recs[pub].append(cr)

                for pub, p_list in pub_recs.items():
                    if len(p_list) >= 2:
                        p_list.sort(key=lambda r: str(r.get("published_at") or ""))
                        packages: List[List[Dict[str, Any]]] = []
                        current_pkg: List[Dict[str, Any]] = [p_list[0]]
                        for idx in range(1, len(p_list)):
                            cand = p_list[idx]
                            prev = current_pkg[-1]
                            dt_cand = _parse_dt(cand.get("published_at"))
                            dt_prev = _parse_dt(prev.get("published_at"))
                            cand_links = set(cand.get("linked_article_ids") or [])
                            prev_links = set(prev.get("linked_article_ids") or [])
                            cand_id = cand.get("record_id")
                            prev_id = prev.get("record_id")
                            has_link = (cand_id and cand_id in prev_links) or (prev_id and prev_id in cand_links)
                            dt_start = _parse_dt(current_pkg[0].get("published_at"))
                            within_3d = False
                            if dt_cand and dt_prev:
                                diff_consec = (dt_cand - dt_prev).total_seconds() / 86400.0
                                diff_start = (dt_cand - dt_start).total_seconds() / 86400.0 if dt_start else 0.0
                                if diff_consec <= 3.0 and diff_start <= 3.5:
                                    within_3d = True
                            if has_link or within_3d:
                                current_pkg.append(cand)
                            else:
                                packages.append(current_pkg)
                                current_pkg = [cand]
                        if current_pkg:
                            packages.append(current_pkg)

                        for pkg in packages:
                            if len(pkg) >= 2:
                                earliest_pkg_dt = str(pkg[0].get("published_at") or "unknown")[:10]
                                pkg_raw = f"{pub}:{camp_id}:{earliest_pkg_dt}"
                                pkg_id = f"pkg_{hashlib.sha256(pkg_raw.encode()).hexdigest()[:12]}"
                                for pr in pkg:
                                    pr["package_id"] = pkg_id
                            else:
                                for pr in pkg:
                                    pr["package_id"] = None
                    else:
                        for pr in p_list:
                            pr["package_id"] = None

                updated_records.extend(cluster_recs)
            else:
                for cr in cluster_recs:
                    cr["campaign_id"] = None
                    cr["package_id"] = None
                    updated_records.append(cr)

    return updated_records


def run_campaign_clustering(save: bool = True, lookback_days: Optional[int] = None) -> int:
    """
    Fetches sponsored placements, calculates campaign and package clusters,
    and updates BigQuery table. If lookback_days is None, clusters the full historical dataset.
    """
    bq = get_bigquery_client()
    date_filter = ""
    if lookback_days is not None:
        date_filter = f"AND s.published_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {lookback_days} DAY)"

    query = f"""
    SELECT s.record_id, s.publisher, s.source_platform, s.content_type, s.content_url,
           s.title, s.published_at, s.sponsors_raw, s.campaign_id, s.package_id,
           COALESCE(
             (SELECT c.resolved_sponsor_id FROM UNNEST(s.classifications) c WHERE c.resolved_sponsor_id IS NOT NULL AND TRIM(c.resolved_sponsor_id) != '' LIMIT 1),
             (SELECT c.normalized_sponsor FROM UNNEST(s.classifications) c WHERE c.normalized_sponsor IS NOT NULL AND TRIM(c.normalized_sponsor) != '' LIMIT 1),
             s.sponsors_raw[SAFE_OFFSET(0)]
           ) AS resolved_sponsor
    FROM `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` s
    WHERE s.deleted_at IS NULL
      {date_filter}
    ORDER BY s.published_at
    """
    rows = [dict(r) for r in bq.query(query).result()]
    if not rows:
        logger.info("No records found for campaign clustering.")
        return 0

    clustered = cluster_campaigns_and_packages(rows)
    logger.info(f"Clustered {len(clustered)} records into campaign flights and publisher packages.")

    if save and clustered:
        deduped = list({r["record_id"]: r for r in clustered}.values())
        update_sql = f"""
        UPDATE `{config.GCP_PROJECT}.{config.BQ_DATASET}.{config.BQ_SPONSORS_TABLE}` AS T
        SET
          campaign_id = S.campaign_id,
          package_id = S.package_id,
          classifications = ARRAY(
            SELECT AS STRUCT c.* REPLACE(
              S.campaign_id AS campaign_id,
              S.package_id AS package_id
            )
            FROM UNNEST(T.classifications) AS c
          )
        FROM UNNEST(@records) AS S
        WHERE T.record_id = S.record_id
        """
        from google.cloud import bigquery
        
        # Execute in chunks of 500 to stay well within BigQuery query parameter limits
        chunk_size = 500
        for i in range(0, len(deduped), chunk_size):
            chunk = deduped[i:i + chunk_size]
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
                            for r in chunk
                        ],
                    )
                ]
            )
            job = bq.query(update_sql, job_config=job_config)
            job.result()
        logger.info(f"Updated campaign/package clusters for {len(deduped)} records in BigQuery.")

    return len(clustered)
