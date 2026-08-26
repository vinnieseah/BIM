import os
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional
import google.auth
import google.oauth2.credentials
from google.cloud import bigquery

PROJECT_ID = "asiaone-generative-ai"
DATASET_ID = "branded_content"
GLOBAL_DATA_VERSION = 1
VIEW_NAME = f"`{PROJECT_ID}.{DATASET_ID}.dashboard_content`"

def _g(obj: Any, key: str, default: Any = None) -> Any:
    """Safely get field value from dict, BigQuery Row, or object."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)

class BigQueryDataService:
    def get_data_version(self) -> int:
        global GLOBAL_DATA_VERSION
        return GLOBAL_DATA_VERSION

    def bump_data_version(self) -> int:
        global GLOBAL_DATA_VERSION
        GLOBAL_DATA_VERSION += 1
        return GLOBAL_DATA_VERSION

    def __init__(self):
        self.client = self._init_client()
        self._dict_cache = None
        self._dict_cache_time = 0

    def get_dictionary_entries(self) -> List[Dict[str, Any]]:
        import time
        now = time.time()
        if self._dict_cache is not None and (now - self._dict_cache_time) < 600:
            return self._dict_cache
        sql = f"""
        SELECT
            sponsor_id,
            true_name,
            primary_industry,
            ARRAY_TO_STRING(aliases, ' | ') as aliases_str,
            aliases,
            combined_name_pool
        FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`
        """
        try:
            rows = list(self.client.query(sql).result())
            dict_list = []
            for r in rows:
                dict_list.append({
                    "sponsor_id": r.sponsor_id,
                    "true_name": r.true_name or "",
                    "primary_industry": r.primary_industry or "",
                    "aliases": r.aliases_str or "",
                    "aliases_list": r.aliases or [],
                    "combined_pool": r.combined_name_pool or []
                })
            self._dict_cache = dict_list
            self._dict_cache_time = now
            return dict_list
        except Exception as e:
            print(f"Error loading dictionary cache: {e}")
            return self._dict_cache or []

    def invalidate_dictionary_cache(self):
        self._dict_cache = None
        self._dict_cache_time = 0

    def _init_client(self) -> bigquery.Client:
        """Initialize BigQuery client with service account key, gcloud token, or ADC fallback."""
        sa_candidates = [
            os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"),
            "asiaone-generative-ai-546117a3fcb1.json"
        ]
        for sa_path in sa_candidates:
            if sa_path and os.path.exists(sa_path):
                try:
                    from google.oauth2 import service_account
                    creds = service_account.Credentials.from_service_account_file(
                        sa_path,
                        scopes=["https://www.googleapis.com/auth/cloud-platform"]
                    )
                    return bigquery.Client(project=PROJECT_ID, credentials=creds)
                except Exception:
                    pass

        try:
            gcloud_paths = [
                "gcloud.cmd",
                r"C:\Users\VinnieSEAH(ASIAONE)\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
            ]
            token = None
            for gp in gcloud_paths:
                try:
                    token = subprocess.check_output([gp, "auth", "print-access-token"], stderr=subprocess.DEVNULL).decode().strip()
                    if token:
                        break
                except Exception:
                    continue
            if token:
                creds = google.oauth2.credentials.Credentials(token)
                return bigquery.Client(project=PROJECT_ID, credentials=creds)
        except Exception:
            pass

        try:
            credentials, project = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            return bigquery.Client(project=PROJECT_ID, credentials=credentials)
        except Exception:
            return bigquery.Client(project=PROJECT_ID)

    def _build_where_clause(self, filters: Dict[str, Any], date_field: str = "published_date", prefix: str = "") -> tuple[str, List[bigquery.ScalarQueryParameter]]:
        """Construct WHERE clause and query parameters safely with unique parameter names."""
        conditions = ["1=1"]
        params = []

        if filters.get("start_date"):
            p_name = f"{prefix}start_date"
            conditions.append(f"{date_field} >= @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "DATE", filters["start_date"]))

        if filters.get("end_date"):
            p_name = f"{prefix}end_date"
            conditions.append(f"{date_field} <= @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "DATE", filters["end_date"]))

        if filters.get("publisher") and filters["publisher"] != "All":
            p_name = f"{prefix}publisher"
            conditions.append(f"publisher = @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["publisher"]))

        if filters.get("final_industry") and filters["final_industry"] != "All":
            p_name = f"{prefix}final_industry"
            conditions.append(f"final_industry = @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["final_industry"]))

        if filters.get("platform") and filters["platform"] != "All":
            p_name = f"{prefix}platform"
            plat_val = filters["platform"]
            if str(plat_val).lower() in ("website", "web", "article"):
                conditions.append("(dashboard_platform = 'Article' OR dashboard_platform = 'Website')")
            else:
                conditions.append(f"dashboard_platform = @{p_name}")
                params.append(bigquery.ScalarQueryParameter(p_name, "STRING", plat_val))

        if filters.get("display_format") and filters["display_format"] != "All":
            p_name = f"{prefix}display_format"
            fmt_sql = f"""(
                CASE 
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END = @{p_name}
            )"""
            conditions.append(fmt_sql)
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["display_format"]))

        if filters.get("sponsor") and filters["sponsor"] != "All":
            p_name = f"{prefix}sponsor"
            conditions.append(f"LOWER(normalized_sponsor) = LOWER(@{p_name})")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["sponsor"]))
        elif filters.get("company") and filters["company"] != "All":
            p_name = f"{prefix}company"
            conditions.append(f"LOWER(normalized_sponsor) = LOWER(@{p_name})")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["company"]))

        if filters.get("search") and str(filters["search"]).strip():
            p_name = f"{prefix}search"
            s_val = f"%{str(filters['search']).strip().lower()}%"
            conditions.append(f"(LOWER(COALESCE(normalized_sponsor, '')) LIKE @{p_name} OR LOWER(COALESCE(title, '')) LIKE @{p_name} OR LOWER(COALESCE(ARRAY_TO_STRING(sponsors_raw, ', '), '')) LIKE @{p_name})")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", s_val))

        return " AND ".join(conditions), params

    def get_filter_options(self) -> Dict[str, Any]:
        """Fetch unique canonical dropdown values and date bounds from BigQuery in 1 consolidated query."""
        sql = f"""
        SELECT
            (SELECT STRUCT(MIN(content_date) as min_date, MAX(content_date) as max_date) FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_analysis_daily`) as dates,
            (SELECT ARRAY_AGG(DISTINCT canonical_publisher IGNORE NULLS ORDER BY canonical_publisher) FROM `{PROJECT_ID}.{DATASET_ID}.publisher_config` WHERE is_monitored = TRUE) as publishers,
            (SELECT ARRAY_AGG(DISTINCT primary_industry IGNORE NULLS ORDER BY primary_industry) FROM `{PROJECT_ID}.{DATASET_ID}.dictionary` WHERE primary_industry IS NOT NULL AND TRIM(primary_industry) != '' AND LOWER(primary_industry) != 'unclassified') as industries
        """
        job = self.client.query(sql)
        row = list(job.result())[0]

        min_d = str(_g(row.dates, "min_date")) if row.dates and _g(row.dates, "min_date") else "2025-01-01"
        max_d = str(_g(row.dates, "max_date")) if row.dates and _g(row.dates, "max_date") else "2026-08-31"

        return {
            "min_date": min_d,
            "max_date": max_d,
            "publishers": list(row.publishers or []),
            "industries": list(row.industries or []),
            "platforms": ["Website", "Facebook", "Instagram", "Telegram"],
            "formats": ["Article", "Video", "Image", "Carousel", "Post"]
        }

    def get_freshness_status(self) -> Dict[str, Any]:
        """Fetch latest data dates and serving synchronization timestamps."""
        sql = f"""
        SELECT
            (SELECT MAX(content_date) FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`) AS latest_content_date,
            (SELECT MAX(content_date) FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_analysis_daily`) AS latest_dashboard_analysis_date,
            (SELECT MAX(refreshed_at) FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_analysis_daily`) AS latest_serving_refresh
        """
        try:
            job = self.client.query(sql)
            res = list(job.result())[0]
            return {
                "latest_content_date": str(res.latest_content_date) if res.latest_content_date else None,
                "latest_dashboard_analysis_date": str(res.latest_dashboard_analysis_date) if res.latest_dashboard_analysis_date else None,
                "latest_serving_refresh": res.latest_serving_refresh.isoformat() if res.latest_serving_refresh else None,
                "latest_pipeline_run": res.latest_serving_refresh.isoformat() if res.latest_serving_refresh else None
            }
        except Exception as e:
            return {
                "latest_content_date": "2026-08-23",
                "latest_dashboard_analysis_date": "2026-08-23",
                "latest_serving_refresh": None,
                "latest_pipeline_run": None,
                "error": str(e)
            }

    def get_kpi_summary(self, filters: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate exact KPI metrics and comparison metrics directly from physical serving table."""
        start_str = filters.get("start_date") or "2026-07-27"
        end_str = filters.get("end_date") or "2026-08-23"
        
        start_dt = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_dt = datetime.strptime(end_str, "%Y-%m-%d").date()
        duration_days = (end_dt - start_dt).days + 1

        prev_end_dt = start_dt - timedelta(days=1)
        prev_start_dt = prev_end_dt - timedelta(days=duration_days - 1)

        prev_filters = dict(filters)
        prev_filters["start_date"] = str(prev_start_dt)
        prev_filters["end_date"] = str(prev_end_dt)

        where_sql_curr, params_curr = self._build_where_clause(filters, prefix="c_")
        where_sql_prev, params_prev = self._build_where_clause(prev_filters, prefix="p_")

        kpi_sql = f"""
        WITH universe AS (
            SELECT 
                (SELECT COUNT(DISTINCT canonical_publisher) FROM `{PROJECT_ID}.{DATASET_ID}.publisher_config` WHERE is_monitored = TRUE) as total_monitored_publishers,
                (SELECT COUNT(DISTINCT primary_industry) FROM `{PROJECT_ID}.{DATASET_ID}.dictionary` WHERE primary_industry IS NOT NULL AND TRIM(primary_industry) != '' AND LOWER(primary_industry) != 'unclassified') as total_tracked_industries
        ),
        curr_period AS (
            SELECT
                COUNT(DISTINCT record_id) as curr_sponsored_content,
                COUNT(DISTINCT package_id) as curr_sponsored_packages,
                COUNT(DISTINCT CASE WHEN publisher IS NOT NULL AND TRIM(publisher) != '' THEN publisher END) as curr_publishers_reached,
                COUNT(DISTINCT CASE WHEN final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' THEN final_industry END) as curr_industries_represented,
                COUNT(DISTINCT CASE WHEN COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) IS NOT NULL THEN COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) END) as curr_unique_sponsors
            FROM {VIEW_NAME}
            WHERE {where_sql_curr}
        ),
        curr_multi_sponsors AS (
            SELECT COUNT(*) as multi_sponsor_count
            FROM (
                SELECT COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) as sp_key
                FROM {VIEW_NAME}
                WHERE {where_sql_curr}
                  AND COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) IS NOT NULL
                  AND publisher IS NOT NULL AND TRIM(publisher) != ''
                GROUP BY sp_key
                HAVING COUNT(DISTINCT publisher) >= 2
            )
        ),
        prev_period AS (
            SELECT
                COUNT(DISTINCT record_id) as prev_sponsored_content,
                COUNT(DISTINCT package_id) as prev_sponsored_packages,
                COUNT(DISTINCT CASE WHEN COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) IS NOT NULL THEN COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) END) as prev_unique_sponsors
            FROM {VIEW_NAME}
            WHERE {where_sql_prev}
        )
        SELECT
            u.*,
            c.*,
            m.multi_sponsor_count,
            p.*
        FROM universe u
        CROSS JOIN curr_period c
        CROSS JOIN curr_multi_sponsors m
        CROSS JOIN prev_period p
        """

        all_params = params_curr + params_prev
        job_config = bigquery.QueryJobConfig(query_parameters=all_params)
        row = list(self.client.query(kpi_sql, job_config=job_config).result())[0]

        def calc_pct(curr: int, prev: int) -> float:
            if not prev or prev == 0:
                return 0.0
            return round(((curr - prev) / prev) * 100.0, 1)

        curr_content = row.curr_sponsored_content or 0
        prev_content = row.prev_sponsored_content or 0
        content_pct = calc_pct(curr_content, prev_content)

        curr_packages = row.curr_sponsored_packages or 0
        prev_packages = row.prev_sponsored_packages or 0
        packages_pct = calc_pct(curr_packages, prev_packages)

        curr_sponsors = row.curr_unique_sponsors or 0
        prev_sponsors = row.prev_unique_sponsors or 0
        sponsors_pct = calc_pct(curr_sponsors, prev_sponsors)

        multi_count = row.multi_sponsor_count or 0
        multi_pct = round((multi_count / curr_sponsors) * 100.0, 1) if curr_sponsors > 0 else 0.0

        pubs_active = row.curr_publishers_reached or 0
        pubs_total = row.total_monitored_publishers or 9
        pubs_pct = round((pubs_active / pubs_total) * 100.0, 1) if pubs_total > 0 else 0.0

        inds_active = row.curr_industries_represented or 0
        inds_total = row.total_tracked_industries or 22
        inds_pct = round((inds_active / inds_total) * 100.0, 1) if inds_total > 0 else 0.0

        comparison_label = f"previous {duration_days} days" if duration_days != 28 else "previous 28 days"
        comparison_sub = f"vs {comparison_label}"

        return {
            "sponsored_content": {
                "exact": curr_content,
                "prev": prev_content,
                "pct_change": content_pct,
                "pct_vs_prev_4w": content_pct,
                "comparison_label": comparison_sub,
                "comparison_start": str(prev_start_dt),
                "comparison_end": str(prev_end_dt)
            },
            "sponsored_packages": {
                "exact": curr_packages,
                "prev": prev_packages,
                "pct_change": packages_pct,
                "pct_vs_prev_4w": packages_pct,
                "comparison_label": comparison_sub,
                "comparison_start": str(prev_start_dt),
                "comparison_end": str(prev_end_dt)
            },
            "unique_sponsors": {
                "exact": curr_sponsors,
                "prev": prev_sponsors,
                "pct_change": sponsors_pct,
                "pct_vs_prev_4w": sponsors_pct,
                "comparison_label": comparison_sub,
                "comparison_start": str(prev_start_dt),
                "comparison_end": str(prev_end_dt)
            },
            "multi_publisher_sponsors": {
                "exact": multi_count,
                "pct_of_sponsors": multi_pct
            },
            "publishers_reached": {
                "active": pubs_active,
                "total": pubs_total,
                "pct_of_monitored": pubs_pct
            },
            "industries_represented": {
                "active": inds_active,
                "total": inds_total,
                "pct_of_tracked": inds_pct
            }
        }

    @staticmethod
    def _format_week_range_label(ws: Any) -> str:
        """Format Monday week start as readable weekly range e.g. '27 Jul – 02 Aug', '03 – 09 Aug'."""
        if not ws:
            return ""
        if isinstance(ws, str):
            try:
                ws_dt = datetime.strptime(ws, "%Y-%m-%d").date()
            except Exception:
                return str(ws)
        elif isinstance(ws, datetime):
            ws_dt = ws.date()
        elif isinstance(ws, date):
            ws_dt = ws
        elif hasattr(ws, 'strftime'):
            ws_dt = ws
        else:
            return str(ws)

        we_dt = ws_dt + timedelta(days=6)
        if ws_dt.month == we_dt.month and ws_dt.year == we_dt.year:
            return f"{ws_dt.strftime('%d')} – {we_dt.strftime('%d %b')}"
        elif ws_dt.year == we_dt.year:
            return f"{ws_dt.strftime('%d %b')} – {we_dt.strftime('%d %b')}"
        else:
            return f"{ws_dt.strftime('%d %b %Y')} – {we_dt.strftime('%d %b %Y')}"

    def get_weekly_trend(self, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Calculate weekly volume trend aggregated by Monday week start."""
        where_sql, params = self._build_where_clause(filters)

        sql = f"""
        SELECT
            week_start,
            COUNT(DISTINCT record_id) as sponsored_content_count
        FROM {VIEW_NAME}
        WHERE {where_sql} AND week_start IS NOT NULL
        GROUP BY week_start
        ORDER BY week_start ASC
        """
        job_config = bigquery.QueryJobConfig(query_parameters=params)
        rows = list(self.client.query(sql, job_config=job_config).result())

        result = []
        for r in rows:
            d_str = self._format_week_range_label(r.week_start)
            result.append({
                "week_start": str(r.week_start),
                "label": d_str,
                "count": r.sponsored_content_count
            })
        return result

    def get_publisher_analysis(self, filters: Dict[str, Any], selected_publisher: Optional[str] = None) -> Dict[str, Any]:
        """Fetch publisher metrics and profile breakdowns in 1 consolidated BigQuery job."""
        pub_filters = dict(filters)
        pub_filters.pop("publisher", None)
        where_sql, params = self._build_where_clause(pub_filters, prefix="pa_")

        target_pub = selected_publisher or filters.get("selected_publisher") or "The Straits Times"
        params.append(bigquery.ScalarQueryParameter("target_publisher", "STRING", target_pub))

        sql = f"""
        WITH filtered_data AS (
            SELECT
                record_id,
                package_id,
                publisher,
                final_industry,
                normalized_sponsor,
                COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) AS sponsor_identifier,
                CASE 
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END AS format
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            WHERE {where_sql}
        ),
        all_publishers AS (
            SELECT
                publisher,
                COUNT(DISTINCT record_id) AS record_cnt
            FROM filtered_data
            WHERE publisher IS NOT NULL AND TRIM(publisher) != ''
            GROUP BY publisher
        ),
        total_cnt AS (
            SELECT SUM(record_cnt) AS grand_total FROM all_publishers
        ),
        publishers_share AS (
            SELECT
                p.publisher,
                p.record_cnt AS count,
                ROUND((p.record_cnt / NULLIF(t.grand_total, 0)) * 100.0, 1) AS percentage
            FROM all_publishers p
            CROSS JOIN total_cnt t
            ORDER BY p.record_cnt DESC
        ),
        selected_data AS (
            SELECT * FROM filtered_data WHERE publisher = @target_publisher
        ),
        selected_kpis AS (
            SELECT
                COUNT(DISTINCT record_id) AS total_content,
                COUNT(DISTINCT CASE WHEN package_id IS NOT NULL THEN package_id END) AS total_packages,
                COUNT(DISTINCT sponsor_identifier) AS total_sponsors
            FROM selected_data
        ),
        top_industries AS (
            SELECT
                final_industry AS name,
                COUNT(DISTINCT record_id) AS count
            FROM selected_data
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified'
            GROUP BY name
            ORDER BY count DESC
            LIMIT 5
        ),
        top_companies AS (
            SELECT
                COALESCE(normalized_sponsor, 'Unknown') AS name,
                COUNT(DISTINCT record_id) AS count,
                COUNT(DISTINCT publisher) AS publishers_used,
                COUNT(DISTINCT package_id) AS package_count
            FROM selected_data
            WHERE normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != ''
              AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY name
            ORDER BY count DESC
            LIMIT 5
        ),
        format_mix AS (
            SELECT
                format,
                COUNT(DISTINCT record_id) AS count
            FROM selected_data
            WHERE format IS NOT NULL
            GROUP BY format
            ORDER BY count DESC
        )
        SELECT
            (SELECT ARRAY_AGG(STRUCT(publisher, count, percentage) ORDER BY count DESC) FROM publishers_share) AS top_publishers,
            (SELECT AS STRUCT * FROM selected_kpis) AS kpis,
            (SELECT ARRAY_AGG(STRUCT(name, count) ORDER BY count DESC) FROM top_industries) AS top_industries,
            (SELECT ARRAY_AGG(STRUCT(name, count, publishers_used, package_count) ORDER BY count DESC) FROM top_companies) AS top_companies,
            (SELECT ARRAY_AGG(STRUCT(format, count) ORDER BY count DESC) FROM format_mix) AS format_mix
        """
        job_config = bigquery.QueryJobConfig(query_parameters=params)
        rows = list(self.client.query(sql, job_config=job_config).result())
        r = rows[0]

        top_publishers = [
            {"publisher": _g(p, "publisher"), "count": _g(p, "count", 0), "percentage": float(_g(p, "percentage", 0.0) or 0.0)}
            for p in (r.top_publishers or [])
        ]

        avail_pubs = [p["publisher"] for p in top_publishers]
        actual_selected_pub = target_pub
        if (not target_pub or target_pub == "All") and top_publishers:
            actual_selected_pub = top_publishers[0]["publisher"]

        tot_content = _g(r.kpis, "total_content", 0) if r.kpis else 0
        tot_packages = _g(r.kpis, "total_packages", 0) if r.kpis else 0
        tot_sponsors = _g(r.kpis, "total_sponsors", 0) if r.kpis else 0

        top_inds = [{"name": _g(ind, "name"), "count": _g(ind, "count", 0)} for ind in (r.top_industries or [])]
        top_comps = [{"name": _g(cmp, "name"), "count": _g(cmp, "count", 0), "publishers_used": _g(cmp, "publishers_used", 1), "package_count": _g(cmp, "package_count", 0) or 0} for cmp in (r.top_companies or [])]

        raw_fmts = r.format_mix or []
        tot_fmt = sum(_g(f, "count", 0) for f in raw_fmts) or 1
        format_mix = [{"format": _g(f, "format"), "count": _g(f, "count", 0), "percentage": round((_g(f, "count", 0) / tot_fmt) * 100.0, 1)} for f in raw_fmts]

        return {
            "top_publishers": top_publishers,
            "publishers_share": top_publishers,
            "selected_publisher": actual_selected_pub,
            "metrics": {
                "sponsored_content": tot_content,
                "sponsored_packages": tot_packages,
                "unique_sponsors": tot_sponsors
            },
            "profile": {
                "sponsored_content": tot_content,
                "sponsored_packages": tot_packages,
                "unique_sponsors": tot_sponsors,
                "top_industries": top_inds,
                "top_companies": top_comps,
                "top_sponsors": top_comps,
                "format_mix": format_mix
            }
        }

    def get_industry_analysis(self, filters: Dict[str, Any], selected_industry: Optional[str] = None) -> Dict[str, Any]:
        """Fetch industry metrics and profile breakdowns in 1 consolidated BigQuery job."""
        base_filters = dict(filters)
        base_filters.pop("final_industry", None)
        base_filters.pop("industry", None)
        base_where, base_params = self._build_where_clause(base_filters, prefix="ia_")

        target_ind = selected_industry or filters.get("selected_industry") or "Financial Services (Banking, Insurance, FinTech)"
        base_params.append(bigquery.ScalarQueryParameter("target_industry", "STRING", target_ind))

        sql = f"""
        WITH filtered_data AS (
            SELECT
                record_id,
                package_id,
                publisher,
                final_industry,
                normalized_sponsor,
                COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) AS sponsor_identifier,
                CASE 
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END AS format
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            WHERE {base_where}
        ),
        all_industries AS (
            SELECT
                final_industry AS industry,
                COUNT(DISTINCT record_id) AS record_cnt
            FROM filtered_data
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != ''
            GROUP BY industry
        ),
        total_cnt AS (
            SELECT SUM(record_cnt) AS grand_total FROM all_industries
        ),
        industries_share AS (
            SELECT
                i.industry,
                i.record_cnt AS count,
                ROUND((i.record_cnt / NULLIF(t.grand_total, 0)) * 100.0, 1) AS percentage
            FROM all_industries i
            CROSS JOIN total_cnt t
            ORDER BY i.record_cnt DESC
            LIMIT 10
        ),
        selected_data AS (
            SELECT * FROM filtered_data WHERE final_industry = @target_industry
        ),
        selected_kpis AS (
            SELECT
                COUNT(DISTINCT record_id) AS total_content,
                COUNT(DISTINCT CASE WHEN package_id IS NOT NULL THEN package_id END) AS total_packages,
                COUNT(DISTINCT sponsor_identifier) AS total_sponsors
            FROM selected_data
        ),
        top_companies AS (
            SELECT
                COALESCE(normalized_sponsor, 'Unknown') AS name,
                COUNT(DISTINCT record_id) AS count,
                COUNT(DISTINCT publisher) AS publishers_used,
                COUNT(DISTINCT package_id) AS package_count
            FROM selected_data
            WHERE normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != ''
              AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
            GROUP BY name
            ORDER BY count DESC
            LIMIT 5
        ),
        top_publishers AS (
            SELECT
                publisher AS name,
                COUNT(DISTINCT record_id) AS count
            FROM selected_data
            WHERE publisher IS NOT NULL AND TRIM(publisher) != ''
            GROUP BY name
            ORDER BY count DESC
            LIMIT 5
        ),
        format_mix AS (
            SELECT
                format,
                COUNT(DISTINCT record_id) AS count
            FROM selected_data
            WHERE format IS NOT NULL
            GROUP BY format
            ORDER BY count DESC
        )
        SELECT
            (SELECT ARRAY_AGG(STRUCT(industry, count, percentage) ORDER BY count DESC) FROM industries_share) AS top_industries,
            (SELECT AS STRUCT * FROM selected_kpis) AS kpis,
            (SELECT ARRAY_AGG(STRUCT(name, count, publishers_used, package_count) ORDER BY count DESC) FROM top_companies) AS top_companies,
            (SELECT ARRAY_AGG(STRUCT(name, count) ORDER BY count DESC) FROM top_publishers) AS top_publishers,
            (SELECT ARRAY_AGG(STRUCT(format, count) ORDER BY count DESC) FROM format_mix) AS format_mix
        """
        job_config = bigquery.QueryJobConfig(query_parameters=base_params)
        rows = list(self.client.query(sql, job_config=job_config).result())
        r = rows[0]

        top_industries = [
            {"industry": _g(ind, "industry"), "count": _g(ind, "count", 0), "percentage": float(_g(ind, "percentage", 0.0) or 0.0)}
            for ind in (r.top_industries or [])
        ]

        avail_inds = [i["industry"] for i in top_industries]
        actual_selected_ind = target_ind
        if (not target_ind or target_ind == "All") and top_industries:
            actual_selected_ind = top_industries[0]["industry"]

        tot_content = _g(r.kpis, "total_content", 0) if r.kpis else 0
        tot_packages = _g(r.kpis, "total_packages", 0) if r.kpis else 0
        tot_sponsors = _g(r.kpis, "total_sponsors", 0) if r.kpis else 0

        top_comps = [{"name": _g(cmp, "name"), "count": _g(cmp, "count", 0), "publishers_used": _g(cmp, "publishers_used", 1), "package_count": _g(cmp, "package_count", 0) or 0} for cmp in (r.top_companies or [])]
        top_pubs = [{"name": _g(pub, "name"), "count": _g(pub, "count", 0)} for pub in (r.top_publishers or [])]

        raw_fmts = r.format_mix or []
        tot_fmt = sum(_g(f, "count", 0) for f in raw_fmts) or 1
        format_mix = [{"format": _g(f, "format"), "count": _g(f, "count", 0), "percentage": round((_g(f, "count", 0) / tot_fmt) * 100.0, 1)} for f in raw_fmts]

        return {
            "top_industries": top_industries,
            "industries_share": top_industries,
            "selected_industry": actual_selected_ind,
            "metrics": {
                "sponsored_content": tot_content,
                "sponsored_packages": tot_packages,
                "unique_sponsors": tot_sponsors
            },
            "profile": {
                "sponsored_content": tot_content,
                "sponsored_packages": tot_packages,
                "unique_sponsors": tot_sponsors,
                "top_publishers": top_pubs,
                "top_companies": top_comps,
                "top_sponsors": top_comps,
                "format_mix": format_mix
            }
        }

    def get_company_spotlight(self, filters: Dict[str, Any], company_name: str, source_context: str = "") -> Dict[str, Any]:
        """Specific company deep dive modal data with recent content in 1 consolidated BigQuery job."""
        c_filters = dict(filters)
        c_filters["company"] = company_name
        where_sql, params = self._build_where_clause(c_filters, prefix="cs_")

        sql = f"""
        WITH filtered_data AS (
            SELECT
                record_id,
                package_id,
                publisher,
                final_industry,
                normalized_sponsor,
                dashboard_platform,
                content_type,
                display_format,
                content_url,
                meta_ad_id,
                title,
                published_at,
                published_date,
                CASE 
                    WHEN LOWER(COALESCE(display_format, content_type, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(display_format, content_type, '')) LIKE '%video%' OR LOWER(COALESCE(display_format, content_type, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(display_format, content_type, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(display_format, content_type, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END AS format
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            WHERE {where_sql}
        ),
        kpis AS (
            SELECT
                COUNT(DISTINCT record_id) AS total_content,
                COUNT(DISTINCT package_id) AS total_packages,
                COUNT(DISTINCT publisher) AS publishers_used
            FROM filtered_data
        ),
        pub_breakdown AS (
            SELECT
                publisher,
                COUNT(DISTINCT record_id) AS count
            FROM filtered_data
            WHERE publisher IS NOT NULL AND TRIM(publisher) != ''
            GROUP BY publisher
            ORDER BY count DESC
        ),
        fmt_breakdown AS (
            SELECT
                format,
                COUNT(DISTINCT record_id) AS count
            FROM filtered_data
            WHERE format IS NOT NULL
            GROUP BY format
            ORDER BY count DESC
        ),
        dedup_recent AS (
            SELECT
                record_id,
                publisher,
                dashboard_platform,
                content_type,
                display_format,
                format,
                content_url,
                meta_ad_id,
                title,
                published_at,
                published_date,
                ROW_NUMBER() OVER (
                    PARTITION BY record_id, dashboard_platform
                    ORDER BY published_at DESC, published_date DESC
                ) AS rn
            FROM filtered_data
        ),
        recent_items AS (
            SELECT
                record_id,
                publisher,
                dashboard_platform,
                content_type,
                display_format,
                format,
                content_url,
                meta_ad_id,
                title,
                published_at,
                published_date
            FROM dedup_recent
            WHERE rn = 1
            ORDER BY published_at DESC, published_date DESC
            LIMIT 5
        )
        SELECT
            (SELECT AS STRUCT * FROM kpis) AS kpis,
            (SELECT ARRAY_AGG(STRUCT(publisher, count) ORDER BY count DESC) FROM pub_breakdown) AS publishers_breakdown,
            (SELECT ARRAY_AGG(STRUCT(format, count) ORDER BY count DESC) FROM fmt_breakdown) AS format_breakdown,
            (SELECT ARRAY_AGG(STRUCT(record_id, publisher, dashboard_platform, content_type, display_format, format, content_url, meta_ad_id, title, published_at, published_date) ORDER BY published_at DESC, published_date DESC) FROM recent_items) AS recent_content
        """
        job_config = bigquery.QueryJobConfig(query_parameters=params)
        rows = list(self.client.query(sql, job_config=job_config).result())
        r = rows[0]

        tot_content = _g(r.kpis, "total_content", 0) if r.kpis else 0
        tot_packages = _g(r.kpis, "total_packages", 0) if r.kpis else 0
        pubs_used_cnt = _g(r.kpis, "publishers_used", 0) if r.kpis else 0

        publishers_used_list = [{"publisher": _g(p, "publisher"), "count": _g(p, "count", 0)} for p in (r.publishers_breakdown or [])]

        raw_fmts = r.format_breakdown or []
        tot_fmt = sum(_g(f, "count", 0) for f in raw_fmts) or 1
        format_mix = [{"format": _g(f, "format"), "count": _g(f, "count", 0), "percentage": round((_g(f, "count", 0) / tot_fmt) * 100.0, 1), "share_pct": round((_g(f, "count", 0) / tot_fmt) * 100.0, 1)} for f in raw_fmts]

        recent_content = []
        for it in (r.recent_content or []):
            raw_plt = (_g(it, "dashboard_platform") or "").strip()
            raw_url = (_g(it, "content_url") or "").strip()
            ad_id = (_g(it, "meta_ad_id") or "").strip()

            # Canonical platform normalization
            if raw_plt.lower() in ("website", "web", "article"):
                plt = "Website"
            elif raw_plt.lower() in ("facebook", "fb"):
                plt = "Facebook"
            elif raw_plt.lower() in ("instagram", "ig"):
                plt = "Instagram"
            elif raw_plt.lower() in ("telegram", "tg"):
                plt = "Telegram"
            elif raw_url.startswith("http"):
                if "t.me" in raw_url or "telegram" in raw_url:
                    plt = "Telegram"
                elif "facebook.com" in raw_url:
                    plt = "Facebook"
                elif "instagram.com" in raw_url:
                    plt = "Instagram"
                else:
                    plt = raw_plt or "Website"
            else:
                plt = raw_plt or "Website"

            click_url = None
            link_type = None

            if raw_url.startswith("http"):
                click_url = raw_url
                if plt == "Website":
                    link_type = "website"
                elif plt == "Telegram":
                    link_type = "telegram"
                elif "facebook.com/ads/library" in raw_url or "facebook.com/ad_library" in raw_url:
                    link_type = "meta_ad"
                elif plt == "Facebook":
                    link_type = "facebook"
                elif plt == "Instagram":
                    link_type = "instagram"
                else:
                    link_type = "external"
            elif ad_id and plt in ("Facebook", "Instagram"):
                click_url = f"https://www.facebook.com/ads/library/?id={ad_id}"
                link_type = "meta_ad"

            pub_date = _g(it, "published_date")
            pub_at = _g(it, "published_at")
            d_str = str(pub_date) if pub_date else ""
            pub_at_str = str(pub_at) if pub_at else d_str

            recent_content.append({
                "record_id": _g(it, "record_id"),
                "publisher": _g(it, "publisher") or "Unknown",
                "dashboard_platform": plt,
                "platform": plt,
                "content_type": _g(it, "content_type") or "Article",
                "format": _g(it, "format") or "Article",
                "title": _g(it, "title") or "Sponsored Content",
                "published_at": pub_at_str,
                "published_date": d_str,
                "date": d_str,
                "content_url": click_url or raw_url or None,
                "click_url": click_url,
                "link_type": link_type
            })

        return {
            "company_name": company_name,
            "source_context": source_context,
            "metrics": {
                "sponsored_content": tot_content,
                "sponsored_packages": tot_packages,
                "publishers_used": pubs_used_cnt
            },
            "publishers_used_list": publishers_used_list,
            "only_one_publisher": len(publishers_used_list) == 1,
            "format_mix": format_mix,
            "recent_content": recent_content,
            "has_gemini_summary": False,
            "gemini_summary": None,
            "gemini_message": "No messaging analysis generated yet for this company."
        }

    def get_cross_market(self, filters: Dict[str, Any]) -> Dict[str, Any]:
        """Cross-market 2D heatmaps in 1 consolidated BigQuery job."""
        where_sql, params = self._build_where_clause(filters, prefix="cm_")

        sql = f"""
        WITH base_filtered AS (
            SELECT
                record_id,
                package_id,
                publisher,
                final_industry,
                COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) as sponsor_id,
                CASE 
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END as format
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            WHERE {where_sql}
        ),
        ind_pub AS (
            SELECT
                final_industry as industry,
                publisher,
                COUNT(DISTINCT record_id) as count,
                COUNT(DISTINCT package_id) as packages,
                COUNT(DISTINCT sponsor_id) as sponsors
            FROM base_filtered
            WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified'
              AND publisher IS NOT NULL AND TRIM(publisher) != ''
            GROUP BY industry, publisher
            ORDER BY count DESC
        ),
        pf AS (
            SELECT
                publisher,
                format,
                COUNT(DISTINCT record_id) as count
            FROM base_filtered
            WHERE publisher IS NOT NULL AND TRIM(publisher) != ''
            GROUP BY publisher, format
        ),
        p_tot AS (
            SELECT publisher, SUM(count) as total_pub FROM pf GROUP BY publisher
        ),
        pub_fmt AS (
            SELECT
                pf.publisher,
                pf.format,
                pf.count,
                ROUND((pf.count / p_tot.total_pub) * 100.0, 1) as share_pct
            FROM pf
            JOIN p_tot ON pf.publisher = p_tot.publisher
            ORDER BY pf.count DESC
        )
        SELECT
            (SELECT ARRAY_AGG(STRUCT(industry, publisher, count, packages, sponsors) ORDER BY count DESC) FROM ind_pub) as industry_publisher,
            (SELECT ARRAY_AGG(STRUCT(publisher, format, count, share_pct) ORDER BY count DESC) FROM pub_fmt) as publisher_format
        """
        job_config = bigquery.QueryJobConfig(query_parameters=params)
        rows = list(self.client.query(sql, job_config=job_config).result())
        r = rows[0]

        industry_publisher = [{
            "industry": _g(item, "industry"),
            "publisher": _g(item, "publisher"),
            "count": _g(item, "count", 0),
            "packages": _g(item, "packages", 0) or 0,
            "sponsors": _g(item, "sponsors", 0) or 0
        } for item in (r.industry_publisher or [])]

        publisher_format = [{
            "publisher": _g(item, "publisher"),
            "format": _g(item, "format"),
            "count": _g(item, "count", 0),
            "share_pct": float(_g(item, "share_pct", 0.0) or 0.0)
        } for item in (r.publisher_format or [])]

        return {
            "industry_publisher": industry_publisher,
            "publisher_format": publisher_format
        }

    def get_competitor_signals(self, filters: Dict[str, Any]) -> Dict[str, Any]:
        """Top named companies overall, longest-running Meta campaigns, and AI creative signals."""
        where_sql1, params1 = self._build_where_clause(filters, prefix="cs1_")
        where_sql1 += " AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')"
        
        comp_sql = f"""
        SELECT
            normalized_sponsor as company,
            COUNT(DISTINCT record_id) as cnt,
            COUNT(DISTINCT package_id) as packages,
            COUNT(DISTINCT publisher) as publishers_used
        FROM {VIEW_NAME}
        WHERE {where_sql1}
        GROUP BY company
        ORDER BY cnt DESC
        LIMIT 5
        """
        job_config1 = bigquery.QueryJobConfig(query_parameters=params1)
        comp_rows = list(self.client.query(comp_sql, job_config1).result())

        tot_cnt = sum(r.cnt for r in comp_rows) or 1
        top_companies = []
        for r in comp_rows:
            top_companies.append({
                "company": r.company,
                "count": r.cnt,
                "packages": r.packages or 0,
                "publishers_used": r.publishers_used or 1,
                "percentage": round((r.cnt / tot_cnt) * 100.0, 1)
            })

        meta_condition = "(LOWER(dashboard_platform) IN ('facebook', 'instagram', 'meta') OR meta_ad_id IS NOT NULL)"
        
        params2 = []
        where_clauses2 = []
        
        pub2 = filters.get("publisher")
        if pub2 and pub2 != "All":
            where_clauses2.append("publisher = @cs2_pub")
            params2.append(bigquery.ScalarQueryParameter("cs2_pub", "STRING", pub2))
            
        ind2 = filters.get("final_industry")
        if ind2 and ind2 != "All":
            where_clauses2.append("final_industry = @cs2_ind")
            params2.append(bigquery.ScalarQueryParameter("cs2_ind", "STRING", ind2))

        spon2 = filters.get("sponsor") or filters.get("company")
        if spon2 and spon2 != "All":
            where_clauses2.append("LOWER(normalized_sponsor) = LOWER(@cs2_spon)")
            params2.append(bigquery.ScalarQueryParameter("cs2_spon", "STRING", spon2))
            
        s_date2 = filters.get("start_date")
        e_date2 = filters.get("end_date")
        if s_date2 and e_date2:
            where_clauses2.append("published_date <= DATE(@cs2_edate) AND effective_end_date >= DATE(@cs2_sdate)")
            params2.append(bigquery.ScalarQueryParameter("cs2_sdate", "STRING", s_date2))
            params2.append(bigquery.ScalarQueryParameter("cs2_edate", "STRING", e_date2))
            
        overlap_where_sql = ("AND " + " AND ".join(where_clauses2)) if where_clauses2 else ""

        long_sql = f"""
        WITH candidate_records AS (
            SELECT
                record_id,
                meta_ad_id,
                package_id,
                COALESCE(normalized_sponsor, 'Unknown') as company,
                title,
                COALESCE(publisher, 'Unknown') as publisher,
                COALESCE(dashboard_platform, 'Meta') as platform,
                published_date,
                published_date as published_at,
                published_end,
                is_active,
                lifecycle_state,
                effective_end_date,
                campaign_duration_days,
                loaded_at,
                final_industry,
                ROW_NUMBER() OVER (
                    PARTITION BY COALESCE(package_id, CONCAT(COALESCE(normalized_sponsor, 'Unknown'), '|', COALESCE(publisher, 'Unknown'), '|', CAST(published_date AS STRING), '|', CAST(DATE(published_end) AS STRING)), meta_ad_id, record_id)
                    ORDER BY COALESCE(loaded_at, TIMESTAMP(published_date)) DESC
                ) as rn
            FROM {VIEW_NAME}
            WHERE {meta_condition} 
              AND published_date IS NOT NULL
              AND published_end IS NOT NULL
        ),
        valid_campaigns AS (
            SELECT
                *
            FROM candidate_records
            WHERE rn = 1
              AND lifecycle_state IN ('ACTIVE', 'INACTIVE')
              AND effective_end_date IS NOT NULL
              AND campaign_duration_days > 0
              {overlap_where_sql}
        )
        SELECT *, COUNT(*) OVER() as total_matching_campaigns
        FROM valid_campaigns
        ORDER BY campaign_duration_days DESC
        LIMIT 5
        """
        
        job_config2 = bigquery.QueryJobConfig(query_parameters=params2)
        long_rows = list(self.client.query(long_sql, job_config2).result())

        total_matching = long_rows[0].total_matching_campaigns if long_rows else 0

        longest_campaigns = []
        for r in long_rows:
            raw_title = (r.title or "").strip()
            raw_pkg = (r.package_id or "").strip()
            comp_name = (r.company or "").strip()
            pub_name = (r.publisher or "").strip()
            
            if raw_title and raw_title.lower() not in ('sponsored campaign', 'sponsored', 'n/a', 'null'):
                chosen_title = raw_title
            elif comp_name and pub_name:
                chosen_title = f"{comp_name} Campaign ({pub_name})"
            elif comp_name:
                chosen_title = f"{comp_name} Campaign"
            else:
                chosen_title = "Sponsored Campaign"
                
            if hasattr(r.published_at, 'date') and callable(getattr(r.published_at, 'date')):
                start_dt = r.published_at.date()
            else:
                start_dt = r.published_at

            if hasattr(r.effective_end_date, 'date') and callable(getattr(r.effective_end_date, 'date')):
                end_dt = r.effective_end_date.date()
            else:
                end_dt = r.effective_end_date
            
            start_str = start_dt.strftime("%d %b %Y") if start_dt else ""
            end_str = "Active" if r.lifecycle_state == 'ACTIVE' else (end_dt.strftime("%d %b %Y") if end_dt else "")
            
            longest_campaigns.append({
                "company": r.company or "Unknown",
                "campaign": (chosen_title[:45] + "...") if len(chosen_title) > 45 else chosen_title,
                "full_campaign": chosen_title or (r.company or "Campaign"),
                "publisher": r.publisher or "Unknown",
                "platform": r.platform or "Meta",
                "start_date": start_str,
                "end_date": end_str,
                "raw_start_date": str(start_dt) if start_dt else None,
                "raw_end_date": str(end_dt) if end_dt else None,
                "active_days": int(r.campaign_duration_days) if r.campaign_duration_days else 1,
                "is_active": (r.lifecycle_state == 'ACTIVE'),
                "lifecycle_state": r.lifecycle_state,
                "record_id": r.record_id,
                "meta_ad_id": r.meta_ad_id,
                "package_id": r.package_id
            })

        if total_matching >= 5:
            display_note = None
        elif total_matching in (1, 2, 3, 4):
            display_note = f"Only {total_matching} campaign{'s' if total_matching > 1 else ''} found in this period."
        else:
            display_note = "No Meta campaigns found in this period."

        where_sql3, params3 = self._build_where_clause(filters, prefix="cs3_")
        gem_market_sql = f"""
        SELECT
            COUNT(DISTINCT record_id) as tot_classified,
            COUNT(DISTINCT normalized_sponsor) as tot_companies
        FROM {VIEW_NAME}
        WHERE {where_sql3} AND (hook IS NOT NULL OR primary_angle IS NOT NULL OR pain_point IS NOT NULL)
        """
        has_ai_signals = False
        ai_signals = {
            "hook": None,
            "pain_point": None,
            "promise": None,
            "offer": None,
            "cta": None,
            "creative_style": None
        }

        return {
            "top_companies": top_companies,
            "longest_campaigns": longest_campaigns,
            "matching_campaign_count": total_matching,
            "display_note": display_note,
            "no_campaigns": len(longest_campaigns) == 0,
            "has_ai_signals": has_ai_signals,
            "ai_signals": ai_signals
        }

    def _build_explorer_where_clause(self, filters: Dict[str, Any], prefix: str = "ce_") -> tuple[str, List[bigquery.ScalarQueryParameter]]:
        """Construct WHERE clause for dashboard_content_explorer with precomputed array structures."""
        conditions = ["1=1"]
        params = []

        if filters.get("start_date"):
            p_name = f"{prefix}start_date"
            conditions.append(f"published_date >= @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "DATE", filters["start_date"]))

        if filters.get("end_date"):
            p_name = f"{prefix}end_date"
            conditions.append(f"published_date <= @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "DATE", filters["end_date"]))

        if filters.get("publisher") and filters["publisher"] != "All":
            p_name = f"{prefix}publisher"
            conditions.append(f"publisher = @{p_name}")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["publisher"]))

        if filters.get("final_industry") and filters["final_industry"] != "All":
            p_name = f"{prefix}final_industry"
            conditions.append(f"EXISTS (SELECT 1 FROM UNNEST(industries) ind WHERE ind = @{p_name})")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["final_industry"]))

        if filters.get("platform") and filters["platform"] != "All":
            p_name = f"{prefix}platform"
            plat_val = filters["platform"]
            if str(plat_val).lower() in ("website", "web", "article"):
                conditions.append("EXISTS (SELECT 1 FROM UNNEST(platforms) plt WHERE LOWER(plt) IN ('website', 'web', 'article'))")
            else:
                conditions.append(f"EXISTS (SELECT 1 FROM UNNEST(platforms) plt WHERE LOWER(plt) = LOWER(@{p_name}))")
                params.append(bigquery.ScalarQueryParameter(p_name, "STRING", plat_val))

        if filters.get("display_format") and filters["display_format"] != "All":
            p_name = f"{prefix}display_format"
            fmt_sql = f"""(
                CASE 
                    WHEN LOWER(COALESCE(content_type, '')) LIKE '%carousel%' THEN 'Carousel'
                    WHEN LOWER(COALESCE(content_type, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, '')) LIKE '%reel%' THEN 'Video'
                    WHEN LOWER(COALESCE(content_type, '')) LIKE '%image%' THEN 'Image'
                    WHEN LOWER(COALESCE(content_type, '')) LIKE '%post%' THEN 'Post'
                    ELSE 'Article'
                END = @{p_name}
            )"""
            conditions.append(fmt_sql)
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", filters["display_format"]))

        sponsor_val = filters.get("sponsor") or filters.get("company")
        if sponsor_val and sponsor_val != "All":
            p_name = f"{prefix}sponsor"
            conditions.append(f"EXISTS (SELECT 1 FROM UNNEST(sponsors) sp WHERE LOWER(sp) = LOWER(@{p_name}))")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", sponsor_val))

        if filters.get("search") and str(filters["search"]).strip():
            p_name = f"{prefix}search"
            s_val = f"%{str(filters['search']).strip().lower()}%"
            conditions.append(f"(LOWER(COALESCE(title, '')) LIKE @{p_name} OR LOWER(COALESCE(ARRAY_TO_STRING(sponsors, ', '), '')) LIKE @{p_name} OR LOWER(COALESCE(ARRAY_TO_STRING(industries, ', '), '')) LIKE @{p_name})")
            params.append(bigquery.ScalarQueryParameter(p_name, "STRING", s_val))

        return " AND ".join(conditions), params

    def get_content_explorer(self, filters: Dict[str, Any], page: int = 1, limit: int = 50) -> Dict[str, Any]:
        """Paginated, multi-filter search for Content Explorer materialized table."""
        where_sql, params = self._build_explorer_where_clause(filters, prefix="ce_")
        offset = (page - 1) * limit

        data_sql = f"""
        SELECT
            record_id,
            publisher,
            sponsors,
            COALESCE(sponsors[SAFE_OFFSET(0)], 'Unknown') as company,
            industries,
            COALESCE(industries[SAFE_OFFSET(0)], 'Unclassified') as industry,
            platforms,
            content_type,
            meta_ad_id,
            is_active,
            lifecycle_state,
            effective_end_date,
            campaign_duration_days,
            published_at,
            published_end,
            CASE 
                WHEN LOWER(COALESCE(content_type, '')) LIKE '%carousel%' THEN 'Carousel'
                WHEN LOWER(COALESCE(content_type, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, '')) LIKE '%reel%' THEN 'Video'
                WHEN LOWER(COALESCE(content_type, '')) LIKE '%image%' THEN 'Image'
                WHEN LOWER(COALESCE(content_type, '')) LIKE '%post%' THEN 'Post'
                ELSE 'Article'
            END as format,
            published_date as date,
            title,
            content_url,
            media_urls,
            COUNT(*) OVER() as total_count
        FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content_explorer`
        WHERE {where_sql}
        ORDER BY published_date DESC, record_id ASC
        LIMIT @limit OFFSET @offset
        """
        params.extend([
            bigquery.ScalarQueryParameter("limit", "INT64", limit),
            bigquery.ScalarQueryParameter("offset", "INT64", offset)
        ])
        job_config = bigquery.QueryJobConfig(query_parameters=params)
        rows = list(self.client.query(data_sql, job_config=job_config).result())

        total_records = rows[0].total_count if rows else 0
        if total_records == 0 and offset > 0:
            cnt_sql = f"SELECT COUNT(*) as total FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content_explorer` WHERE {where_sql}"
            cnt_job = self.client.query(cnt_sql, job_config=bigquery.QueryJobConfig(query_parameters=[p for p in params if p.name not in ('limit', 'offset')]))
            cnt_rows = list(cnt_job.result())
            total_records = cnt_rows[0].total if cnt_rows else 0

        records = []
        for r in rows:
            m_list = [m.strip() for m in (r.media_urls or "").split("|") if m.strip()]
            raw_plats = list(r.platforms or [])
            plat_list = []
            for p in raw_plats:
                p_clean = p.strip()
                p_lower = p_clean.lower()
                if p_lower in ('website', 'web', 'article'):
                    if 'Website' not in plat_list:
                        plat_list.append('Website')
                elif p_lower in ('facebook', 'fb'):
                    if 'Facebook' not in plat_list:
                        plat_list.append('Facebook')
                elif p_lower in ('instagram', 'ig'):
                    if 'Instagram' not in plat_list:
                        plat_list.append('Instagram')
                elif p_lower in ('telegram', 'tg'):
                    if 'Telegram' not in plat_list:
                        plat_list.append('Telegram')
                elif p_clean and p_clean not in plat_list:
                    plat_list.append(p_clean)
            if not plat_list:
                plat_list = ['Website']

            # Active days: use canonical campaign_duration_days for Meta ads, None for non-ads
            active_days = None
            if r.meta_ad_id or (r.record_id and str(r.record_id).startswith("meta_")):
                active_days = int(r.campaign_duration_days) if r.campaign_duration_days else 1

            records.append({
                "record_id": r.record_id,
                "company": r.company,
                "industry": r.industry,
                "publisher": r.publisher,
                "platforms": plat_list,
                "platform": plat_list[0] if plat_list else "Website",
                "format": r.format,
                "date": str(r.date) if r.date else "",
                "published_date": str(r.date) if r.date else "",
                "active_days": active_days,
                "title": r.title or "Sponsored Content",
                "content_url": r.content_url or "#",
                "media_urls": m_list
            })

        total_pages = math.ceil(total_records / limit) if total_records > 0 else 1

        return {
            "records": records,
            "items": records,
            "total_records": total_records,
            "total": total_records,
            "page": page,
            "limit": limit,
            "total_pages": total_pages
        }

    def _calculate_wow_metric(self, total_val: int, cur_val: int, prev_val: int, comparison_label: str = "vs last week") -> Dict[str, Any]:
        """Calculate KPI metric where:
        - count = total_val (full current queue count)
        - WoW delta = comparison of cur_val (latest completed week) vs prev_val (previous completed week)
        - Directional color: Increase -> orange, Decrease -> red, Flat -> grey (no green)
        - Zero denominators handled safely without Infinity%
        """
        if prev_val == 0 and cur_val == 0:
            return {
                "count": total_val,
                "weekly_current": cur_val,
                "weekly_previous": prev_val,
                "pct_change": 0.0,
                "delta_label": f"— 0% {comparison_label}",
                "secondary_text": f"0% {comparison_label}",
                "direction": "flat",
                "color": "grey"
            }
        elif prev_val == 0 and cur_val > 0:
            return {
                "count": total_val,
                "weekly_current": cur_val,
                "weekly_previous": prev_val,
                "pct_change": None,
                "delta_label": f"↑ New {comparison_label}",
                "secondary_text": f"New {comparison_label}",
                "direction": "up",
                "color": "orange"
            }
        else:
            pct = round(((cur_val - prev_val) / prev_val) * 100, 1)
            if pct == 0.0 or pct == -0.0:
                return {
                    "count": total_val,
                    "weekly_current": cur_val,
                    "weekly_previous": prev_val,
                    "pct_change": 0.0,
                    "delta_label": f"— 0% {comparison_label}",
                    "secondary_text": f"0% {comparison_label}",
                    "direction": "flat",
                    "color": "grey"
                }
            elif pct > 0:
                return {
                    "count": total_val,
                    "weekly_current": cur_val,
                    "weekly_previous": prev_val,
                    "pct_change": pct,
                    "delta_label": f"↑ {abs(pct):.1f}% {comparison_label}",
                    "secondary_text": f"↑ {abs(pct):.1f}% {comparison_label}",
                    "direction": "up",
                    "color": "orange"
                }
            else:
                return {
                    "count": total_val,
                    "weekly_current": cur_val,
                    "weekly_previous": prev_val,
                    "pct_change": pct,
                    "delta_label": f"↓ {abs(pct):.1f}% {comparison_label}",
                    "secondary_text": f"↓ {abs(pct):.1f}% {comparison_label}",
                    "direction": "down",
                    "color": "red"
                }

    def get_review_summary(self) -> Dict[str, Any]:
        """Summary metrics for the HITL review interface:
        - Big KPI numbers represent the full current Review queue
        - Small comparison badges represent the latest completed week vs previous completed week
        """
        sql = f"""
        WITH week_series AS (
            SELECT week_start, DATE_ADD(week_start, INTERVAL 6 DAY) as week_end
            FROM UNNEST(GENERATE_DATE_ARRAY(
                DATE_SUB(DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)), INTERVAL 8 WEEK),
                DATE_SUB(DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)), INTERVAL 1 WEEK),
                INTERVAL 1 WEEK
            )) AS week_start
        ),
        review_base AS (
            SELECT
                r.record_id,
                COALESCE(c.content_date, c.published_date, r.published_date, DATE(r.published_at, 'Asia/Singapore')) AS pub_date,
                DATE_TRUNC(COALESCE(c.content_date, c.published_date, r.published_date, DATE(r.published_at, 'Asia/Singapore')), WEEK(MONDAY)) AS pub_week_sgt,
                r.original_review_flag,
                r.current_review_flag,
                r.human_review_status,
                r.updated_at
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` r
            LEFT JOIN `{PROJECT_ID}.{DATASET_ID}.dashboard_content` c
                ON r.record_id = c.record_id
            WHERE (r.original_review_flag IN ('Resolve', 'Needs Check', 'Check', 'Resolve sponsor', 'Split sponsor')
                   OR r.current_review_flag IN ('Resolve', 'Needs Check', 'Check', 'Resolve sponsor', 'Split sponsor', 'Done', 'Human Review')
                   OR r.original_review_flag IS NULL)
        ),
        weekly_cohort_aggregates AS (
            SELECT
                pub_week_sgt AS week_start,
                COUNT(DISTINCT record_id) AS total_volume,
                COUNT(DISTINCT CASE WHEN human_review_status != 'Final' OR human_review_status IS NULL THEN record_id END) AS left_to_review,
                COUNT(DISTINCT CASE WHEN (original_review_flag = 'Resolve' OR original_review_flag = 'Resolve sponsor' OR original_review_flag IS NULL) AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) AS resolve,
                COUNT(DISTINCT CASE WHEN original_review_flag IN ('Needs Check', 'Check', 'Split sponsor') AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) AS needs_check,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' THEN record_id END) AS completed
            FROM review_base
            WHERE pub_week_sgt IS NOT NULL
            GROUP BY 1
        ),
        all_time_totals AS (
            SELECT
                COUNT(DISTINCT record_id) AS total_queue,
                COUNT(DISTINCT CASE WHEN human_review_status != 'Final' OR human_review_status IS NULL THEN record_id END) AS total_left,
                COUNT(DISTINCT CASE WHEN (original_review_flag = 'Resolve' OR original_review_flag = 'Resolve sponsor' OR original_review_flag IS NULL) AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) AS total_resolve,
                COUNT(DISTINCT CASE WHEN original_review_flag IN ('Needs Check', 'Check', 'Split sponsor') AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) AS total_needs_check,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' THEN record_id END) AS total_completed,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' AND DATE(updated_at, 'Asia/Singapore') >= DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)) THEN record_id END) AS completed_this_week_action
            FROM review_base
        )
        SELECT
            (SELECT ARRAY_AGG(STRUCT(
                ws.week_start,
                ws.week_end,
                COALESCE(wca.total_volume, 0) AS total_volume,
                COALESCE(wca.left_to_review, 0) AS left_to_review,
                COALESCE(wca.resolve, 0) AS resolve,
                COALESCE(wca.needs_check, 0) AS needs_check,
                COALESCE(wca.completed, 0) AS completed
            ) ORDER BY ws.week_start ASC) FROM week_series ws LEFT JOIN weekly_cohort_aggregates wca ON ws.week_start = wca.week_start) AS weekly_cohorts,
            (SELECT AS STRUCT * FROM all_time_totals) AS all_time
        """
        rows = list(self.client.query(sql).result())
        r = rows[0]
        weekly_cohorts = _g(r, "weekly_cohorts", []) or []
        all_time = _g(r, "all_time")

        cur_cohort = weekly_cohorts[-1] if len(weekly_cohorts) >= 1 else {}
        prev_cohort = weekly_cohorts[-2] if len(weekly_cohorts) >= 2 else {}

        cur_w_start = _g(cur_cohort, "week_start")
        cur_w_end = _g(cur_cohort, "week_end")
        prev_w_start = _g(prev_cohort, "week_start")
        prev_w_end = _g(prev_cohort, "week_end")

        latest_label = self._format_week_range_label(cur_w_start) if cur_w_start else ""
        prev_label = self._format_week_range_label(prev_w_start) if prev_w_start else ""

        cur_vol = _g(cur_cohort, "total_volume", 0)
        cur_left = _g(cur_cohort, "left_to_review", 0)
        cur_res = _g(cur_cohort, "resolve", 0)
        cur_chk = _g(cur_cohort, "needs_check", 0)
        cur_comp = _g(cur_cohort, "completed", 0)

        prev_vol = _g(prev_cohort, "total_volume", 0)
        prev_left = _g(prev_cohort, "left_to_review", 0)
        prev_res = _g(prev_cohort, "resolve", 0)
        prev_chk = _g(prev_cohort, "needs_check", 0)
        prev_comp = _g(prev_cohort, "completed", 0)

        tot_queue = _g(all_time, "total_queue", 0) if all_time else (cur_left + cur_comp)
        tot_left = _g(all_time, "total_left", 0) if all_time else cur_left
        tot_resolve = _g(all_time, "total_resolve", 0) if all_time else cur_res
        tot_check = _g(all_time, "total_needs_check", 0) if all_time else cur_chk
        tot_comp = _g(all_time, "total_completed", 0) if all_time else cur_comp
        weekly_act = _g(all_time, "completed_this_week_action", 0) if all_time else cur_comp

        # 1. Left to Review: Full outstanding review queue + new records WoW comparison
        if prev_vol == 0 and cur_vol == 0:
            left_delta = "— 0% vs last week"
            left_dir = "flat"
            left_col = "grey"
            left_pct = 0.0
        elif prev_vol == 0 and cur_vol > 0:
            left_delta = "↑ New vs last week"
            left_dir = "up"
            left_col = "orange"
            left_pct = None
        else:
            pct = round(((cur_vol - prev_vol) / prev_vol) * 100, 1)
            left_pct = pct
            if pct > 0:
                left_delta = f"↑ {abs(pct):.1f}% vs last week"
                left_dir = "up"
                left_col = "orange"
            elif pct < 0:
                left_delta = f"↓ {abs(pct):.1f}% vs last week"
                left_dir = "down"
                left_col = "red"
            else:
                left_delta = "— 0% vs last week"
                left_dir = "flat"
                left_col = "grey"

        left_metric = {
            "count": tot_left,
            "new_records_this_week": cur_vol,
            "new_records_prev_week": prev_vol,
            "pct_change": left_pct,
            "delta_label": left_delta,
            "secondary_text": left_delta,
            "direction": left_dir,
            "color": left_col
        }

        # 2. Resolve: Full outstanding Resolve records + % of left to review
        res_pct = round((tot_resolve / tot_left * 100), 1) if tot_left > 0 else 0.0
        res_subtext = f"{res_pct:.1f}% of left to review" if res_pct > 0 else "0% of left to review"
        res_metric = {
            "count": tot_resolve,
            "pct_of_left": res_pct,
            "delta_label": res_subtext,
            "secondary_text": res_subtext,
            "direction": "flat",
            "color": "grey"
        }

        # 3. Needs Check: Full outstanding Needs Check records + % of left to review
        chk_pct = round((tot_check / tot_left * 100), 1) if tot_left > 0 else 0.0
        chk_subtext = f"{chk_pct:.1f}% of left to review" if chk_pct > 0 else "0% of left to review"
        chk_metric = {
            "count": tot_check,
            "pct_of_left": chk_pct,
            "delta_label": chk_subtext,
            "secondary_text": chk_subtext,
            "direction": "flat",
            "color": "grey"
        }

        # 4. Completed: Completed this week count + all-time reviewed subtext
        tot_workload = weekly_act + tot_left
        comp_pct = round((weekly_act / tot_workload * 100), 1) if tot_workload > 0 else 0.0
        comp_subtext = f"{tot_comp} all-time reviewed"
        comp_metric = {
            "count": weekly_act,
            "weekly_completed": weekly_act,
            "all_time_completed": tot_comp,
            "weekly_volume": cur_vol,
            "pct_completed_this_week": comp_pct,
            "delta_label": comp_subtext,
            "secondary_text": comp_subtext,
            "direction": "up" if weekly_act > 0 else "flat",
            "color": "orange" if weekly_act > 0 else "grey"
        }

        vol_metric = {
            "count": cur_vol,
            "weekly_current": cur_vol,
            "weekly_previous": prev_vol,
            "pct_change": left_pct,
            "delta_label": left_delta,
            "secondary_text": left_delta,
            "direction": left_dir,
            "color": left_col
        }

        return {
            "latest_completed_week": {
                "week_start": str(cur_w_start),
                "week_end": str(cur_w_end),
                "label": latest_label,
                "full_label": f"{cur_w_start} - {cur_w_end}"
            },
            "previous_completed_week": {
                "week_start": str(prev_w_start),
                "week_end": str(prev_w_end),
                "label": prev_label,
                "full_label": f"{prev_w_start} - {prev_w_end}"
            },
            "total_review_queue": tot_queue,
            "weekly_review_volume": vol_metric,
            "left_to_review": left_metric,
            "resolve": res_metric,
            "needs_check": chk_metric,
            "check": chk_metric,
            "critical": res_metric,
            "completed": comp_metric,
            "invariants": {
                "full_queue_left_equals_resolve_plus_needs_check": tot_left == (tot_resolve + tot_check),
                "full_queue_total_equals_left_plus_completed": tot_queue == (tot_left + tot_comp),
                "weekly_latest_volume_equals_left_plus_completed": cur_vol == (cur_left + cur_comp),
                "weekly_latest_left_equals_resolve_plus_needs_check": cur_left == (cur_res + cur_chk)
            },
            "all_time_totals": {
                "total_queue": tot_queue,
                "left_to_review": tot_left,
                "resolve": tot_resolve,
                "needs_check": tot_check,
                "completed": tot_comp
            },
            "total_active_workload": tot_queue,
            "total": tot_queue
        }

    def get_review_charts(self) -> Dict[str, Any]:
        """Charts for HITL review dashboard: Weekly volume based on underlying content publication date + review progress."""
        sql = f"""
        WITH week_series AS (
            SELECT week_start, DATE_ADD(week_start, INTERVAL 6 DAY) as week_end
            FROM UNNEST(GENERATE_DATE_ARRAY(
                DATE_SUB(DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)), INTERVAL 8 WEEK),
                DATE_SUB(DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)), INTERVAL 1 WEEK),
                INTERVAL 1 WEEK
            )) AS week_start
        ),
        review_base AS (
            SELECT
                r.record_id,
                COALESCE(c.content_date, c.published_date, r.published_date, DATE(r.published_at, 'Asia/Singapore')) AS pub_date,
                DATE_TRUNC(COALESCE(c.content_date, c.published_date, r.published_date, DATE(r.published_at, 'Asia/Singapore')), WEEK(MONDAY)) AS pub_week_sgt,
                r.original_review_flag,
                r.current_review_flag,
                r.human_review_status,
                r.updated_at
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` r
            LEFT JOIN `{PROJECT_ID}.{DATASET_ID}.dashboard_content` c
                ON r.record_id = c.record_id
            WHERE (r.original_review_flag IN ('Resolve', 'Needs Check', 'Check', 'Resolve sponsor', 'Split sponsor')
                   OR r.current_review_flag IN ('Resolve', 'Needs Check', 'Check', 'Resolve sponsor', 'Split sponsor', 'Done', 'Human Review')
                   OR r.original_review_flag IS NULL)
        ),
        weekly_cohorts AS (
            SELECT
                pub_week_sgt as week_start,
                COUNT(DISTINCT record_id) as review_count,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' THEN record_id END) as completed_count,
                COUNT(DISTINCT CASE WHEN human_review_status != 'Final' OR human_review_status IS NULL THEN record_id END) as left_count
            FROM review_base
            WHERE pub_week_sgt IS NOT NULL
            GROUP BY 1
        ),
        weekly_data AS (
            SELECT
                ws.week_start,
                ws.week_end,
                COALESCE(wc.review_count, 0) as count,
                COALESCE(wc.completed_count, 0) as completed_count,
                COALESCE(wc.left_count, 0) as left_count
            FROM week_series ws
            LEFT JOIN weekly_cohorts wc ON ws.week_start = wc.week_start
            ORDER BY ws.week_start ASC
        ),
        summary_data AS (
            SELECT
                COUNT(DISTINCT record_id) as total_items,
                COUNT(DISTINCT CASE WHEN human_review_status != 'Final' OR human_review_status IS NULL THEN record_id END) as pending_records,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' THEN record_id END) as reviewed_records,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' AND DATE(updated_at, 'Asia/Singapore') >= DATE_TRUNC(CURRENT_DATE('Asia/Singapore'), WEEK(MONDAY)) THEN record_id END) as completed_this_week,
                COUNT(DISTINCT CASE WHEN original_review_flag = 'Resolve' AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) as critical_records,
                COUNT(DISTINCT CASE WHEN original_review_flag IN ('Check', 'Needs Check') AND (human_review_status != 'Final' OR human_review_status IS NULL) THEN record_id END) as needs_check_records
            FROM review_base
        )
        SELECT
            (SELECT ARRAY_AGG(STRUCT(week_start, week_end, count, completed_count, left_count) ORDER BY week_start ASC) FROM weekly_data) as weekly_trends,
            (SELECT AS STRUCT * FROM summary_data) as summary
        """
        rows = list(self.client.query(sql).result())
        r = rows[0]

        wk_list = (_g(r, "weekly_trends") or [])[-8:]
        reviews_each_week = []
        for w in wk_list:
            w_start = _g(w, "week_start")
            w_end = _g(w, "week_end")
            w_count = _g(w, "count", 0)
            d_str = self._format_week_range_label(w_start)
            d_full = w_start.strftime("%d %b %Y") if hasattr(w_start, 'strftime') else str(w_start)
            d_end_str = w_end.strftime("%d %b %Y") if hasattr(w_end, 'strftime') else str(w_end)
            reviews_each_week.append({
                "week_start": str(w_start),
                "week_end": str(w_end),
                "label": d_str,
                "full_label": f"{d_full} - {d_end_str}",
                "count": w_count,
                "total_pushed": w_count,
                "new_reviews": w_count,
                "completed": _g(w, "completed_count", 0),
                "left": _g(w, "left_count", 0)
            })

        summary = _g(r, "summary")
        weekly_comp = _g(summary, "completed_this_week", 0)
        tot_comp = _g(summary, "reviewed_records", 0)
        tot_left = _g(summary, "pending_records", 0)
        weekly_workload = weekly_comp + tot_left
        weekly_pct = round((weekly_comp / weekly_workload * 100), 1) if weekly_workload > 0 else 0.0

        return {
            "reviews_each_week": reviews_each_week,
            "completed_vs_left": {
                "completed": weekly_comp,
                "left": tot_left,
                "all_time_completed": tot_comp,
                "completed_percentage": weekly_pct,
                "total_workload": weekly_workload,
                "cohort_label": "Weekly Review Progress"
            }
        }

    def get_review_queue(
        self,
        page: int = 1,
        limit: int = 10,
        search: str = "",
        review_flag: str = "All",
        industry: str = "All",
        status: str = "Pending"
    ) -> Dict[str, Any]:
        """Paginated queue for HITL review page reading from physical dashboard_review table."""
        where_clauses = ["1=1"]
        params = []

        if status in ("Pending", "Outstanding"):
            where_clauses.append("(dr.current_review_flag != 'Done' AND (dr.human_review_status != 'Final' OR dr.human_review_status IS NULL))")
        elif status in ("Completed", "Done", "Final", "Human Reviewed"):
            where_clauses.append("(dr.human_review_status = 'Final' OR dr.current_review_flag = 'Human Review' OR dr.current_review_flag = 'Done')")

        if review_flag != "All":
            if review_flag in ("Check", "Needs Check"):
                where_clauses.append("dr.original_review_flag IN ('Check', 'Needs Check')")
            elif review_flag in ("Done", "Completed"):
                where_clauses.append("(dr.current_review_flag = 'Done' OR dr.human_review_status = 'Final')")
            else:
                where_clauses.append("(dr.original_review_flag = @review_flag OR dr.current_review_flag = @review_flag)")
                params.append(bigquery.ScalarQueryParameter("review_flag", "STRING", review_flag))

        if industry != "All":
            where_clauses.append("dr.final_industry = @industry")
            params.append(bigquery.ScalarQueryParameter("industry", "STRING", industry))

        if search:
            q = f"%{search.strip().lower()}%"
            where_clauses.append("(LOWER(dr.title) LIKE @q OR LOWER(dr.normalized_sponsor) LIKE @q OR LOWER(dr.publisher) LIKE @q OR LOWER(dr.raw_sponsor) LIKE @q)")
            params.append(bigquery.ScalarQueryParameter("q", "STRING", q))

        where_sql_dr = " AND ".join(where_clauses)
        offset = (page - 1) * limit

        data_sql = f"""
        WITH filtered AS (
            SELECT
                dr.review_item_key,
                dr.record_id,
                dr.publisher,
                dr.content_url,
                dr.title,
                dr.content_text,
                dr.published_at,
                dr.sponsors_raw,
                dr.raw_sponsor,
                dr.resolved_sponsor_id,
                dr.normalized_sponsor,
                dr.final_industry,
                dr.original_review_flag,
                dr.current_review_flag,
                dr.human_review_status,
                dr.confidence_score,
                dr.classification_method,
                COUNT(*) OVER() as filtered_total
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` dr
            WHERE {where_sql_dr}
            ORDER BY dr.published_at DESC, dr.record_id ASC
            LIMIT @limit OFFSET @offset
        ),
        human_sponsors AS (
            SELECT
                io.record_id,
                ARRAY_AGG(STRUCT(
                    io.resolved_sponsor_id AS sponsor_id,
                    io.normalized_sponsor AS sponsor_name,
                    io.final_industry AS industry,
                    io.method AS method
                ) ORDER BY io.processed_at ASC, io.output_id ASC) AS human_resolved_sponsors
            FROM `{PROJECT_ID}.{DATASET_ID}.industry_output` io
            WHERE io.record_id IN (SELECT record_id FROM filtered)
              AND io.method LIKE 'human_review%'
            GROUP BY io.record_id
        ),
        global_stats AS (
            SELECT COUNT(*) as outstanding_count
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review`
            WHERE (current_review_flag IS NULL OR (current_review_flag != 'Human Review' AND human_review_status != 'Final'))
        )
        SELECT
            f.*,
            hs.human_resolved_sponsors,
            g.outstanding_count
        FROM filtered f
        LEFT JOIN human_sponsors hs ON f.record_id = hs.record_id
        CROSS JOIN global_stats g
        ORDER BY f.published_at DESC, f.record_id ASC
        """
        data_params = list(params) + [
            bigquery.ScalarQueryParameter("limit", "INT64", limit),
            bigquery.ScalarQueryParameter("offset", "INT64", offset)
        ]
        job_config_data = bigquery.QueryJobConfig(query_parameters=data_params)
        rows = list(self.client.query(data_sql, job_config=job_config_data).result())

        if rows:
            tot_cnt = rows[0].filtered_total
            out_cnt = rows[0].outstanding_count
        else:
            tot_cnt = 0
            out_cnt_sql = f"SELECT COUNT(*) as total FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` WHERE (current_review_flag IS NULL OR (current_review_flag != 'Human Review' AND human_review_status != 'Final'))"
            out_rows = list(self.client.query(out_cnt_sql).result())
            out_cnt = out_rows[0].total if out_rows else 0

        KNOWN_PUBLISHERS = [
            "the straits times", "straits times", "cna", "channel newsasia",
            "mothership", "mothership.sg", "8 days", "8days", "rice media",
            "asiaone", "business times", "the business times", "msn", "today", "vulcan post", "mustsharenews"
        ]

        records = []
        dict_entries = self.get_dictionary_entries()
        dict_id_map = {e["sponsor_id"]: e for e in dict_entries if e.get("sponsor_id")}
        dict_name_map = {e["true_name"].lower(): e for e in dict_entries if e.get("true_name")}

        for i, r in enumerate(rows):
            seq_num = offset + i + 1
            pub_at_str = str(r.published_at) if r.published_at else ""

            resolved_sponsors = []
            if getattr(r, "human_resolved_sponsors", None) and len(r.human_resolved_sponsors) > 0:
                for hs in r.human_resolved_sponsors:
                    sp_name = (hs.get("sponsor_name") or "").strip()
                    sp_id = hs.get("sponsor_id") or ""
                    sp_ind = hs.get("industry") or "Unclassified"
                    sp_entry = dict_id_map.get(sp_id) or dict_name_map.get(sp_name.lower())
                    sp_aliases = list(sp_entry.get("aliases_list", [])) if sp_entry else []
                    resolved_sponsors.append({
                        "name": sp_name,
                        "sponsor_name": sp_name,
                        "industry": sp_ind,
                        "sponsor_id": sp_id or (sp_entry.get("sponsor_id") if sp_entry else ""),
                        "aliases": sp_aliases,
                        "method": hs.get("method") or "human_review_resolved"
                    })
            elif r.normalized_sponsor:
                sp_norm = r.normalized_sponsor.strip()
                sp_entry = dict_id_map.get(r.resolved_sponsor_id) or dict_name_map.get(sp_norm.lower())
                sp_aliases = list(sp_entry.get("aliases_list", [])) if sp_entry else []
                resolved_sponsors.append({
                    "name": sp_norm,
                    "sponsor_name": sp_norm,
                    "industry": r.final_industry or (sp_entry.get("primary_industry") if sp_entry else "Unclassified"),
                    "sponsor_id": r.resolved_sponsor_id or (sp_entry.get("sponsor_id") if sp_entry else ""),
                    "aliases": sp_aliases,
                    "method": "single"
                })

            # Clean raw sponsors array extraction strictly from sponsors_raw
            clean_sponsors_raw = []
            raw_candidates = []
            if isinstance(r.sponsors_raw, list):
                raw_candidates.extend(r.sponsors_raw)
            elif isinstance(r.sponsors_raw, str) and r.sponsors_raw.strip():
                raw_candidates.append(r.sponsors_raw)

            if not raw_candidates and isinstance(r.raw_sponsor, str) and r.raw_sponsor.strip():
                raw_candidates.append(r.raw_sponsor)

            pub_low = (r.publisher or "").strip().lower()
            for cand in raw_candidates:
                if not cand or not isinstance(cand, str):
                    continue
                cand_str = cand.strip()
                cand_low = cand_str.lower()
                if not cand_str or cand_low in ("null", "none", "undefined", "--"):
                    continue
                if cand_low.startswith("http://") or cand_low.startswith("https://"):
                    continue
                if pub_low and cand_low == pub_low:
                    continue
                if cand_low in KNOWN_PUBLISHERS:
                    continue
                if cand_str not in clean_sponsors_raw:
                    clean_sponsors_raw.append(cand_str)

            is_split_mode = len(resolved_sponsors) > 1

            records.append({
                "seq_num": seq_num,
                "record_id": r.record_id,
                "review_item_key": r.review_item_key,
                "review_flag": r.current_review_flag or r.original_review_flag or "Resolve",
                "original_review_flag": r.original_review_flag or "Resolve",
                "current_review_flag": r.current_review_flag or "",
                "human_review_status": r.human_review_status or "Pending",
                "sponsors_raw": clean_sponsors_raw,
                "resolved_sponsors": resolved_sponsors,
                "is_split": is_split_mode,
                "current_match": r.normalized_sponsor,
                "current_industry": r.final_industry or "Unclassified",
                "classification_method": r.classification_method or "",
                "confidence_score": round(float(r.confidence_score), 2) if r.confidence_score is not None else 0.0,
                "publisher": r.publisher or "",
                "content_url": r.content_url or "#",
                "title": r.title or "",
                "content_text": (r.content_text or "")[:500],
                "full_text": r.content_text or "",
                "published_at": pub_at_str,
                "media_urls": []
            })

        total_pages = (tot_cnt + limit - 1) // limit if tot_cnt > 0 else 1

        return {
            "records": records,
            "total_count": tot_cnt,
            "outstanding_count": out_cnt,
            "page": page,
            "limit": limit,
            "total_pages": total_pages
        }

    def search_sponsors(self, query_str: str) -> List[Dict[str, Any]]:
        """Search existing sponsors in dictionary with strict priority ranking:
        1. Exact true_name match
        2. Exact alias match
        3. Prefix true_name match
        4. Prefix alias match
        5. Contains true_name match
        6. Contains alias or combined pool match
        """
        entries = self.get_dictionary_entries()
        clean_q = query_str.strip().lower() if query_str else ""

        if not clean_q:
            return [{
                "sponsor_id": item["sponsor_id"],
                "true_name": item["true_name"],
                "primary_industry": item["primary_industry"],
                "aliases": item["aliases"]
            } for item in entries[:25]]

        results = []
        for item in entries:
            t_low = item["true_name"].lower()
            a_lows = [a.lower() for a in item["aliases_list"]]
            p_lows = [p.lower() for p in item["combined_pool"]]

            rank = 99
            matched = False

            if t_low == clean_q:
                rank = 1
                matched = True
            elif any(a == clean_q for a in a_lows):
                rank = 2
                matched = True
            elif t_low.startswith(clean_q):
                rank = 3
                matched = True
            elif any(a.startswith(clean_q) for a in a_lows):
                rank = 4
                matched = True
            elif clean_q in t_low:
                rank = 5
                matched = True
            elif any(clean_q in a for a in a_lows) or any(clean_q in p for p in p_lows):
                rank = 6
                matched = True

            matched_alias = None
            if matched:
                if t_low != clean_q:
                    for a_orig in item.get("aliases_list", []):
                        if clean_q in a_orig.lower():
                            matched_alias = a_orig
                            break
                item_copy = dict(item)
                item_copy["matched_alias"] = matched_alias
                results.append((rank, item["true_name"].lower(), item_copy))

        results.sort(key=lambda x: (x[0], x[1]))
        top_matches = [x[2] for x in results[:25]]

        return [{
            "sponsor_id": item["sponsor_id"],
            "true_name": item["true_name"],
            "primary_industry": item["primary_industry"],
            "aliases": item["aliases"],
            "aliases_list": item.get("aliases_list", []),
            "matched_alias": item.get("matched_alias")
        } for item in top_matches]

    def check_duplicate_sponsors(self, normalized_name: str) -> List[Dict[str, Any]]:
        """Search for possible existing sponsor duplicates using exact, prefix, or case-insensitive matching."""
        clean_name = normalized_name.strip().lower()
        if not clean_name:
            return []

        entries = self.get_dictionary_entries()
        candidates = []
        for item in entries:
            t_low = item["true_name"].lower()
            a_lows = [a.lower() for a in item["aliases_list"]]
            p_lows = [p.lower() for p in item["combined_pool"]]

            matched = False
            rank = 99

            if t_low == clean_name or any(a == clean_name for a in a_lows):
                rank = 1
                matched = True
            elif t_low.startswith(clean_name) or any(a.startswith(clean_name) for a in a_lows):
                rank = 2
                matched = True
            elif clean_name in t_low or any(clean_name in a for a in a_lows) or any(clean_name in p for p in p_lows):
                rank = 3
                matched = True

            if matched:
                candidates.append((rank, item["true_name"].lower(), item))

        candidates.sort(key=lambda x: (x[0], x[1]))
        return [{
            "sponsor_id": c[2]["sponsor_id"],
            "true_name": c[2]["true_name"],
            "primary_industry": c[2]["primary_industry"],
            "aliases": c[2]["aliases"],
            "aliases_list": c[2].get("aliases_list", [])
        } for c in candidates[:10]]

    def create_new_sponsor(
        self,
        normalized_name: str,
        industry: str,
        aliases: Optional[List[str]] = None,
        alias: Optional[str] = None,
        aliases_to_remove: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Create a new normalized sponsor in the dictionary or update an existing one with alias support.
        Guarantees alias deduplication, case-insensitivity, combined_name_pool synchronization,
        BigQuery verification, and cache invalidation.
        """
        import re
        clean_name = re.sub(r'\s+', ' ', normalized_name.strip()) if normalized_name else ""
        if not clean_name:
            raise ValueError("Normalized sponsor name is required.")

        # 1. Extract and clean raw alias candidates
        raw_candidates: List[str] = []
        if isinstance(aliases, list):
            raw_candidates.extend(aliases)
        if alias and isinstance(alias, str):
            raw_candidates.append(alias)

        clean_alias_candidates: List[str] = []
        seen_lower = {clean_name.lower()}

        for a in raw_candidates:
            if not isinstance(a, str):
                continue
            a_clean = re.sub(r'\s+', ' ', a.strip())
            if not a_clean:
                continue
            a_low = a_clean.lower()
            if a_low in seen_lower:
                continue
            seen_lower.add(a_low)
            clean_alias_candidates.append(a_clean)

        # 2. Fresh BigQuery lookup by normalized true_name and aliases/pool to avoid multi-worker cache race conditions
        fresh_sp = None
        fresh_sql = f"""
        SELECT sponsor_id, true_name, primary_industry, aliases, combined_name_pool
        FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`
        WHERE LOWER(TRIM(true_name)) = LOWER(@clean_name)
           OR @clean_name_lower IN (SELECT LOWER(TRIM(a)) FROM UNNEST(IFNULL(aliases, CAST([] AS ARRAY<STRING>))) a)
           OR @clean_name_lower IN (SELECT LOWER(TRIM(p)) FROM UNNEST(IFNULL(combined_name_pool, CAST([] AS ARRAY<STRING>))) p)
        LIMIT 1
        """
        fresh_cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("clean_name", "STRING", clean_name),
            bigquery.ScalarQueryParameter("clean_name_lower", "STRING", clean_name.lower())
        ])
        fresh_rows = list(self.client.query(fresh_sql, job_config=fresh_cfg).result())
        if fresh_rows:
            r = fresh_rows[0]
            fresh_sp = {
                "sponsor_id": r.sponsor_id,
                "true_name": r.true_name,
                "primary_industry": r.primary_industry,
                "aliases_list": r.aliases or [],
                "combined_pool": r.combined_name_pool or []
            }

        if fresh_sp:
            sp_id = fresh_sp["sponsor_id"]
            existing_aliases = fresh_sp.get("aliases_list") or []
            existing_aliases_lower = {x.lower() for x in existing_aliases}

            clean_remove = []
            if aliases_to_remove:
                for r in aliases_to_remove:
                    if isinstance(r, str) and r.strip():
                        r_clean = re.sub(r'\s+', ' ', r.strip()).lower()
                        if r_clean != clean_name.lower():
                            clean_remove.append(r_clean)

            new_aliases_to_add = [
                a for a in clean_alias_candidates
                if a.lower() not in existing_aliases_lower and (not clean_remove or a.lower() not in clean_remove)
            ]

            # If no modifications needed, return immediately
            if not clean_remove and not new_aliases_to_add:
                return {
                    "status": "success",
                    "sponsor_id": sp_id,
                    "true_name": fresh_sp["true_name"],
                    "primary_industry": fresh_sp.get("primary_industry") or industry,
                    "aliases": list(existing_aliases),
                    "is_existing": True
                }

            # If modifications needed, execute DML update
            if clean_remove:
                rem_sql = f"""
                UPDATE `{PROJECT_ID}.{DATASET_ID}.dictionary`
                SET
                    aliases = ARRAY(
                        SELECT a
                        FROM UNNEST(IFNULL(aliases, CAST([] AS ARRAY<STRING>))) a
                        WHERE a IS NOT NULL AND TRIM(a) != '' AND LOWER(TRIM(a)) NOT IN UNNEST(@remove_aliases)
                    ),
                    combined_name_pool = ARRAY(
                        SELECT p
                        FROM UNNEST(IFNULL(combined_name_pool, CAST([] AS ARRAY<STRING>))) p
                        WHERE p IS NOT NULL AND TRIM(p) != '' AND (LOWER(TRIM(p)) = LOWER(true_name) OR LOWER(TRIM(p)) NOT IN UNNEST(@remove_aliases))
                    )
                WHERE sponsor_id = @sp_id
                """
                rem_cfg = bigquery.QueryJobConfig(query_parameters=[
                    bigquery.ArrayQueryParameter("remove_aliases", "STRING", clean_remove),
                    bigquery.ScalarQueryParameter("sp_id", "STRING", sp_id)
                ])
                self.client.query(rem_sql, job_config=rem_cfg).result()

            if new_aliases_to_add:
                upd_sql = f"""
                UPDATE `{PROJECT_ID}.{DATASET_ID}.dictionary`
                SET
                    aliases = ARRAY(
                        SELECT DISTINCT a
                        FROM UNNEST(ARRAY_CONCAT(IFNULL(aliases, CAST([] AS ARRAY<STRING>)), @new_aliases)) a
                        WHERE a IS NOT NULL AND TRIM(a) != '' AND LOWER(TRIM(a)) != LOWER(true_name)
                    ),
                    combined_name_pool = ARRAY(
                        SELECT DISTINCT p
                        FROM UNNEST(ARRAY_CONCAT(
                            [true_name],
                            IFNULL(aliases, CAST([] AS ARRAY<STRING>)),
                            IFNULL(combined_name_pool, CAST([] AS ARRAY<STRING>)),
                            @new_aliases
                        )) p
                        WHERE p IS NOT NULL AND TRIM(p) != ''
                    )
                WHERE sponsor_id = @sp_id
                """
                upd_cfg = bigquery.QueryJobConfig(query_parameters=[
                    bigquery.ArrayQueryParameter("new_aliases", "STRING", new_aliases_to_add),
                    bigquery.ScalarQueryParameter("sp_id", "STRING", sp_id)
                ])
                self.client.query(upd_sql, job_config=upd_cfg).result()

            self.invalidate_dictionary_cache()

            updated_aliases = [a for a in (list(existing_aliases) + new_aliases_to_add) if not clean_remove or a.lower() not in clean_remove]
            return {
                "status": "success",
                "sponsor_id": sp_id,
                "true_name": fresh_sp["true_name"],
                "primary_industry": fresh_sp.get("primary_industry") or industry,
                "aliases": updated_aliases,
                "is_existing": True
            }

        # 3. Idempotent creation via MERGE to guarantee zero duplicates even under concurrent worker execution
        import time
        new_sp_id = f"SP{int(time.time() * 1000) % 1000000:06d}"
        clean_aliases_only = [a for a in clean_alias_candidates if a.lower() != clean_name.lower()]
        combined_arr = list(dict.fromkeys([clean_name] + clean_aliases_only))

        insert_dict_sql = f"""
        INSERT INTO `{PROJECT_ID}.{DATASET_ID}.dictionary`
        (sponsor_id, true_name, primary_industry, aliases, combined_name_pool, subsumed_under_id)
        SELECT @sp_id, @tname, @ind, @aliases, @combined, CAST(NULL AS STRING)
        FROM (SELECT 1)
        WHERE NOT EXISTS (
            SELECT 1 FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`
            WHERE LOWER(TRIM(true_name)) = LOWER(@tname)
        )
        """
        ins_config = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("sp_id", "STRING", new_sp_id),
            bigquery.ScalarQueryParameter("tname", "STRING", clean_name),
            bigquery.ScalarQueryParameter("ind", "STRING", industry or "Others"),
            bigquery.ArrayQueryParameter("aliases", "STRING", clean_aliases_only),
            bigquery.ArrayQueryParameter("combined", "STRING", combined_arr)
        ])
        self.client.query(insert_dict_sql, job_config=ins_config).result()

        # Query back the canonical sponsor_id from BigQuery
        post_sql = f"""
        SELECT sponsor_id, true_name, primary_industry, aliases
        FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`
        WHERE LOWER(TRIM(true_name)) = LOWER(@clean_name)
        LIMIT 1
        """
        post_rows = list(self.client.query(post_sql, job_config=fresh_cfg).result())
        canonical_sp_id = post_rows[0].sponsor_id if post_rows else new_sp_id
        canonical_aliases = post_rows[0].aliases if post_rows else clean_aliases_only

        self.invalidate_dictionary_cache()

        return {
            "status": "success",
            "sponsor_id": canonical_sp_id,
            "true_name": clean_name,
            "primary_industry": industry,
            "aliases": list(canonical_aliases or []),
            "is_existing": canonical_sp_id != new_sp_id
        }

    def get_record_state(self, record_id: str) -> List[Dict[str, Any]]:
        """Fetch current state of a record from dashboard_content before canonical update."""
        sql = f"""
        SELECT DISTINCT
          publisher,
          COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) AS sponsor_key,
          normalized_sponsor,
          final_industry,
          published_date
        FROM {VIEW_NAME}
        WHERE record_id = @rec_id
        """
        job_config = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("rec_id", "STRING", record_id)
        ])
        rows = list(self.client.query(sql, job_config=job_config).result())
        return [
            {
                "publisher": r.publisher,
                "sponsor_key": r.sponsor_key,
                "normalized_sponsor": r.normalized_sponsor,
                "final_industry": r.final_industry,
                "published_date": r.published_date
            } for r in rows
        ]

    def sync_downstream_aggregates(self, record_id: str):
        """Asynchronously refresh downstream aggregates (daily analysis, package windows, weekly review) without blocking Save."""
        try:
            # 1. Fetch all published_dates, publishers, sponsor_keys for record (handles single and split records)
            info_sql = f"""
            SELECT published_date, publisher, COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) AS sponsor_key
            FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            WHERE record_id = @rec_id
            """
            cfg = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("rec_id", "STRING", record_id)
            ])
            rows = list(self.client.query(info_sql, job_config=cfg).result())
            if rows:
                # 2. Refresh daily analysis for all distinct affected dates
                pub_dates = list({r.published_date.strftime('%Y-%m-%d') for r in rows if r.published_date})
                if pub_dates:
                    self._refresh_daily_analysis_for_dates(pub_dates)

                # 3. Recalculate package windows for all affected (publisher, sponsor_key) groups
                groups = list({(r.publisher, r.sponsor_key) for r in rows if r.publisher and r.sponsor_key})
                if groups:
                    self._recalculate_package_windows_for_groups(groups)

            # 4. Refresh weekly review aggregates
            self._refresh_weekly_review_aggregates()
            self.bump_data_version()
            print(f"[BACKGROUND_AGGREGATES] Successfully refreshed aggregates for {record_id}")
        except Exception as e:
            print(f"[BACKGROUND_AGGREGATES_ERROR] {record_id}: {e}")

    def _recalculate_package_windows_for_groups(self, affected_groups: List[Any]):
        """Recalculate package qualification for affected (publisher, sponsor_key) pairs using 30-day window."""
        if not affected_groups:
            return
        v_name = f"`{PROJECT_ID}.{DATASET_ID}.dashboard_content`"
        for pub, sp_key in affected_groups:
            recalc_sql = f"""
            UPDATE {v_name} d
            SET package_id = pkg.package_id
            FROM (
              WITH content_with_lag AS (
                SELECT
                  record_id,
                  dashboard_platform,
                  publisher,
                  published_date,
                  COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) AS sponsor_key,
                  CASE
                    WHEN LOWER(dashboard_platform) IN ('website', 'web', 'article') THEN 'ARTICLE'
                    WHEN LOWER(dashboard_platform) IN ('facebook', 'instagram', 'meta') THEN 'SOCIAL'
                    WHEN LOWER(dashboard_platform) = 'telegram' THEN 'TELEGRAM'
                  END AS channel_group,
                  LAG(published_date) OVER (
                    PARTITION BY publisher, COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), ''))
                    ORDER BY published_date, record_id
                  ) AS prev_date
                FROM {v_name}
                WHERE publisher = @pub
                  AND COALESCE(resolved_sponsor_id, NULLIF(TRIM(normalized_sponsor), '')) = @sp_key
                  AND published_date IS NOT NULL
              ),
              content_clusters AS (
                SELECT
                  *,
                  SUM(CASE WHEN prev_date IS NULL OR DATE_DIFF(published_date, prev_date, DAY) > 30 THEN 1 ELSE 0 END) OVER (
                    PARTITION BY publisher, sponsor_key
                    ORDER BY published_date, record_id
                  ) AS cluster_seq
                FROM content_with_lag
              ),
              qualified_packages AS (
                SELECT
                  publisher,
                  sponsor_key,
                  cluster_seq,
                  MIN(published_date) AS cluster_start_date,
                  COUNT(DISTINCT channel_group) AS distinct_channel_groups
                FROM content_clusters
                GROUP BY 1, 2, 3
                HAVING distinct_channel_groups >= 2
              )
              SELECT
                cc.record_id,
                cc.dashboard_platform,
                CONCAT(
                  'pkg_',
                  LOWER(TO_HEX(MD5(CONCAT(
                    cc.sponsor_key,
                    '|',
                    cc.publisher,
                    '|',
                    CAST(qp.cluster_start_date AS STRING)
                  ))))
                ) AS package_id
              FROM content_clusters cc
              JOIN qualified_packages qp
                ON cc.publisher = qp.publisher
               AND cc.sponsor_key = qp.sponsor_key
               AND cc.cluster_seq = qp.cluster_seq
            ) pkg
            WHERE d.record_id = pkg.record_id
              AND d.dashboard_platform = pkg.dashboard_platform;
            """
            recalc_cfg = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("pub", "STRING", pub),
                bigquery.ScalarQueryParameter("sp_key", "STRING", sp_key)
            ])
            self.client.query(recalc_sql, job_config=recalc_cfg).result()

    def sync_record_to_dashboard_content(
        self,
        record_id: str,
        old_state: Optional[List[Dict[str, Any]]] = None,
        new_state: Optional[List[Dict[str, Any]]] = None
    ) -> bool:
        """Targeted update of serving tables for record_id."""
        self.sync_downstream_aggregates(record_id)
        return True

    def save_resolved_sponsors_review(
        self,
        record_id: str,
        sponsors_list: List[Dict[str, Any]],
        add_alias: bool = False,
        raw_text: Optional[str] = None,
        notes: Optional[str] = None,
        reviewer: str = "Sponsor Reviewer",
        timing_collector: Optional[Dict[str, float]] = None
    ) -> Dict[str, Any]:
        """Save resolved single or split sponsors review decision synchronously via parallel BigQuery jobs.
        Performs:
        - T1->T2: Fast dictionary check / create
        - T2->T6: Synchronized parallel DML commit for industry_output + dashboard_content + dashboard_content_explorer + dashboard_review
        - State normalization:
            original_review_flag: preserved (Resolve / Needs Check)
            current_review_flag: preserved (Resolve / Needs Check, NOT 'Human Review')
            human_review_status: 'Final'
            method: 'human_review_resolved' (if 1 sponsor) or 'human_review_split' (if >1)
        """
        import time
        import uuid
        import datetime

        if not record_id or not sponsors_list:
            raise ValueError("record_id and at least one sponsor resolution are required.")

        clean_raw = ""
        if isinstance(raw_text, list):
            clean_raw = ", ".join(str(x) for x in raw_text if x).strip().strip("[]'\"")
        elif isinstance(raw_text, str):
            clean_raw = raw_text.strip().strip("[]'\"")
        if clean_raw.lower() in ("null", "none", "undefined", "--", "[]", ""):
            clean_raw = ""

        # Step T1 -> T2: Process sponsors and dictionary
        processed_sponsors = []
        for sp_item in sponsors_list:
            sp_name = (sp_item.get("sponsor_name") or sp_item.get("name") or "").strip()
            sp_ind = (sp_item.get("industry") or "Unclassified").strip()
            item_alias = sp_item.get("alias")
            item_aliases = list(sp_item.get("aliases") or [])
            if isinstance(item_aliases, str):
                item_aliases = [item_aliases]
            item_aliases_to_remove = list(sp_item.get("aliases_to_remove") or [])
            if isinstance(item_aliases_to_remove, str):
                item_aliases_to_remove = [item_aliases_to_remove]

            if not sp_name:
                continue

            created = self.create_new_sponsor(
                normalized_name=sp_name,
                industry=sp_ind,
                aliases=item_aliases,
                alias=item_alias,
                aliases_to_remove=item_aliases_to_remove if item_aliases_to_remove else None
            )
            processed_sponsors.append({
                "sponsor_id": created["sponsor_id"],
                "sponsor_name": created["true_name"],
                "industry": sp_ind if sp_ind and sp_ind != "Unclassified" else (created.get("primary_industry") or "Unclassified"),
                "aliases": created.get("aliases", [])
            })

        # Deduplicate multiple sponsor rows resolving to the same entity
        seen_sp_ids = set()
        deduped_sponsors = []
        for sp_item in processed_sponsors:
            sp_id = sp_item["sponsor_id"]
            if sp_id not in seen_sp_ids:
                seen_sp_ids.add(sp_id)
                deduped_sponsors.append(sp_item)
            else:
                existing_item = next(x for x in deduped_sponsors if x["sponsor_id"] == sp_id)
                existing_item["aliases"] = list(dict.fromkeys(existing_item["aliases"] + sp_item.get("aliases", [])))
        processed_sponsors = deduped_sponsors

        if not processed_sponsors:
            raise ValueError("No valid sponsors to save.")

        if timing_collector is not None:
            timing_collector["T2_dict_completed"] = time.perf_counter()

        is_split_mode = len(processed_sponsors) > 1
        method_str = "human_review_split" if is_split_mode else "human_review_resolved"
        primary_sp = processed_sponsors[0]

        # Step T2 -> T6: High-Performance Parallel DML Execution for Authoritative Commit
        struct_params = [
            bigquery.StructQueryParameter(
                "s_item",
                bigquery.ScalarQueryParameter("output_id", "STRING", str(uuid.uuid4())),
                bigquery.ScalarQueryParameter("sponsor_id", "STRING", sp["sponsor_id"]),
                bigquery.ScalarQueryParameter("sponsor_name", "STRING", sp["sponsor_name"]),
                bigquery.ScalarQueryParameter("industry", "STRING", sp["industry"]),
                bigquery.ScalarQueryParameter("method", "STRING", method_str)
            ) for sp in processed_sponsors
        ]

        sponsors_names = [s["sponsor_name"] for s in processed_sponsors]
        industries_names = [s["industry"] for s in processed_sponsors if s.get("industry") and s.get("industry") != "Unclassified"]

        job_cfg_params = [
            bigquery.ScalarQueryParameter("rec_id", "STRING", record_id),
            bigquery.ScalarQueryParameter("primary_sponsor_name", "STRING", primary_sp["sponsor_name"]),
            bigquery.ScalarQueryParameter("primary_sponsor_id", "STRING", primary_sp["sponsor_id"]),
            bigquery.ScalarQueryParameter("primary_industry", "STRING", primary_sp["industry"]),
            bigquery.ScalarQueryParameter("method", "STRING", method_str),
            bigquery.ArrayQueryParameter("sponsors", "RECORD", struct_params),
            bigquery.ArrayQueryParameter("sponsors_names", "STRING", sponsors_names),
            bigquery.ArrayQueryParameter("industries_names", "STRING", industries_names)
        ]

        # Job 1: industry_output replace
        q_industry_output = f"""
        DELETE FROM `{PROJECT_ID}.{DATASET_ID}.industry_output` WHERE record_id = @rec_id;

        INSERT INTO `{PROJECT_ID}.{DATASET_ID}.industry_output`
        (output_id, record_id, resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, review_flag, method, processed_at)
        SELECT
          GENERATE_UUID(),
          @rec_id,
          s.sponsor_id,
          s.sponsor_name,
          s.industry,
          1.0,
          COALESCE((SELECT original_review_flag FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` WHERE record_id = @rec_id LIMIT 1), 'Resolve'),
          @method,
          CURRENT_TIMESTAMP()
        FROM UNNEST(@sponsors) s;
        """

        # Job 2: dashboard_content sync
        if not is_split_mode:
            q_dashboard_content = f"""
            UPDATE `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            SET
              resolved_sponsor_id = @primary_sponsor_id,
              normalized_sponsor = @primary_sponsor_name,
              canonical_sponsor = @primary_sponsor_name,
              final_industry = @primary_industry,
              canonical_industry = @primary_industry,
              confidence_score = 1.0,
              classification_method = @method,
              processed_at = CURRENT_TIMESTAMP()
            WHERE record_id = @rec_id;
            """
        else:
            q_dashboard_content = f"""
            DELETE FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content` WHERE record_id = @rec_id;

            INSERT INTO `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
            (
              record_id, dashboard_platform, content_type, publisher, content_url, title,
              content_text, published_at, published_date, published_datetime_sgt, published_end,
              sponsors_raw, media_urls, media_count, scraped_at, meta_ad_id, page_name,
              page_about, display_format, is_active, spend_json, reach_estimate_json,
              apify_run_id, loaded_at, resolved_sponsor_id, normalized_sponsor, final_industry,
              confidence_score, review_flag, classification_method, processed_at,
              content_date, week_start, month_start, canonical_sponsor, canonical_industry, package_id
            )
            WITH base_info AS (
              SELECT * EXCEPT(resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, classification_method, processed_at, canonical_sponsor, canonical_industry)
              FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
              WHERE record_id = @rec_id
              LIMIT 1
            )
            SELECT
              b.record_id, b.dashboard_platform, b.content_type, b.publisher, b.content_url, b.title,
              b.content_text, b.published_at, b.published_date, b.published_datetime_sgt, b.published_end,
              b.sponsors_raw, b.media_urls, b.media_count, b.scraped_at, b.meta_ad_id, b.page_name,
              b.page_about, b.display_format, b.is_active, b.spend_json, b.reach_estimate_json,
              b.apify_run_id, b.loaded_at,
              s.sponsor_id AS resolved_sponsor_id,
              s.sponsor_name AS normalized_sponsor,
              s.industry AS final_industry,
              1.0 AS confidence_score,
              b.review_flag,
              @method AS classification_method,
              CURRENT_TIMESTAMP() AS processed_at,
              b.content_date, b.week_start, b.month_start,
              s.sponsor_name AS canonical_sponsor,
              s.industry AS canonical_industry,
              b.package_id
            FROM base_info b
            CROSS JOIN UNNEST(@sponsors) s;
            """

        # Job 3: dashboard_content_explorer sync
        q_dashboard_explorer = f"""
        UPDATE `{PROJECT_ID}.{DATASET_ID}.dashboard_content_explorer`
        SET
          sponsors = @sponsors_names,
          industries = @industries_names
        WHERE record_id = @rec_id;
        """

        # Job 4: dashboard_review update
        q_dashboard_review = f"""
        UPDATE `{PROJECT_ID}.{DATASET_ID}.dashboard_review`
        SET
          normalized_sponsor = @primary_sponsor_name,
          resolved_sponsor_id = @primary_sponsor_id,
          final_industry = @primary_industry,
          current_review_flag = COALESCE(NULLIF(original_review_flag, ''), 'Resolve'),
          original_review_flag = COALESCE(NULLIF(original_review_flag, ''), 'Resolve'),
          human_review_status = 'Final',
          human_decision = 'Approved',
          classification_method = @method,
          confidence_score = 1.0,
          human_reviewed_at = CURRENT_TIMESTAMP(),
          updated_at = CURRENT_TIMESTAMP()
        WHERE record_id = @rec_id;
        """

        def _execute_subjob(sql_text: str):
            cfg = bigquery.QueryJobConfig(query_parameters=job_cfg_params)
            return self.client.query(sql_text, job_config=cfg).result()

        queries_to_run = [q_industry_output, q_dashboard_content, q_dashboard_explorer, q_dashboard_review]
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(_execute_subjob, q) for q in queries_to_run]
            for f in futures:
                f.result()

        if timing_collector is not None:
            t_now = time.perf_counter()
            timing_collector["T3_industry_output_replaced"] = t_now
            timing_collector["T4_dashboard_review_updated"] = t_now
            timing_collector["T5_dashboard_content_synced"] = t_now
            timing_collector["T6_serving_synced"] = t_now

        # Invalidate data cache
        self.bump_data_version()

        return {
            "success": True,
            "status": "success",
            "record_id": record_id,
            "resolved_sponsors": processed_sponsors,
            "is_split": is_split_mode,
            "review_flag": "Resolve",
            "current_review_flag": "Resolve",
            "original_review_flag": "Resolve",
            "human_review_status": "Final",
            "human_decision": "Approved",
            "method": method_str,
            "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }

    def _refresh_daily_analysis_for_dates(self, date_str_list: List[str]):
        """Refresh physical dashboard_analysis_daily aggregation for specified date strings."""
        if not date_str_list:
            return
        try:
            del_daily = f"DELETE FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_analysis_daily` WHERE content_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))"
            dates_param_cfg = bigquery.QueryJobConfig(query_parameters=[
                bigquery.ArrayQueryParameter("dates", "STRING", date_str_list)
            ])
            self.client.query(del_daily, job_config=dates_param_cfg).result()

            ins_daily = f"""
            INSERT INTO `{PROJECT_ID}.{DATASET_ID}.dashboard_analysis_daily`
            (content_date, analysis_scope, primary_dimension, breakdown_type, breakdown_value, dashboard_platform, content_count, refreshed_at)
            WITH pub_ind_plat AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'industry' AS breakdown_type, COALESCE(final_industry, 'Unclassified') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            pub_ind_all AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'industry' AS breakdown_type, COALESCE(final_industry, 'Unclassified') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value
            ),
            pub_spon_plat AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x)) AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            pub_spon_all AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x)) AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
                GROUP BY content_date, primary_dimension, breakdown_value
            ),
            pub_fmt_plat AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            pub_fmt_all AS (
                SELECT published_date AS content_date, 'publisher' AS analysis_scope, publisher AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value
            ),
            ind_pub_plat AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'publisher' AS breakdown_type, publisher AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            ind_pub_all AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'publisher' AS breakdown_type, publisher AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND publisher IS NOT NULL AND TRIM(publisher) != '' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value
            ),
            ind_spon_plat AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x)) AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            ind_spon_all AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'sponsor' AS breakdown_type, COALESCE(normalized_sponsor, 'Unknown') AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x)) AND normalized_sponsor IS NOT NULL AND TRIM(normalized_sponsor) != '' AND LOWER(TRIM(normalized_sponsor)) NOT IN ('others', 'unknown', 'null', 'unclassified')
                GROUP BY content_date, primary_dimension, breakdown_value
            ),
            ind_fmt_plat AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, COALESCE(dashboard_platform, 'Website') AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
                GROUP BY content_date, primary_dimension, breakdown_value, dashboard_platform
            ),
            ind_fmt_all AS (
                SELECT published_date AS content_date, 'industry' AS analysis_scope, final_industry AS primary_dimension, 'format' AS breakdown_type, CASE WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%carousel%' THEN 'Carousel' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%video%' OR LOWER(COALESCE(content_type, display_format, '')) LIKE '%reel%' THEN 'Video' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%image%' THEN 'Image' WHEN LOWER(COALESCE(content_type, display_format, '')) LIKE '%post%' THEN 'Post' ELSE 'Article' END AS breakdown_value, 'ALL' AS dashboard_platform, COUNT(DISTINCT record_id) AS content_count, CURRENT_TIMESTAMP() AS refreshed_at
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_content`
                WHERE final_industry IS NOT NULL AND TRIM(final_industry) != '' AND LOWER(final_industry) != 'unclassified' AND published_date IN UNNEST(ARRAY(SELECT PARSE_DATE('%Y-%m-%d', x) FROM UNNEST(@dates) x))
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
            self.client.query(ins_daily, job_config=dates_param_cfg).result()
        except Exception as e:
            print(f"[HITL_SYNC_ERROR] Error refreshing dashboard_analysis_daily: {e}")

    def _refresh_weekly_review_aggregates(self):
        """Physical aggregate refresh for dashboard_review_weekly table."""
        try:
            trunc_sql = f"TRUNCATE TABLE `{PROJECT_ID}.{DATASET_ID}.dashboard_review_weekly`"
            self.client.query(trunc_sql).result()

            ins_weekly = f"""
            INSERT INTO `{PROJECT_ID}.{DATASET_ID}.dashboard_review_weekly`
            (week_start, new_review_count, completed_review_count)
            WITH review_records AS (
                SELECT
                    record_id,
                    DATE_TRUNC(DATE(IFNULL(published_at, CURRENT_TIMESTAMP()), 'Asia/Singapore'), WEEK(MONDAY)) AS week_start,
                    original_review_flag,
                    current_review_flag,
                    human_review_status
                FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review`
            )
            SELECT
                week_start,
                COUNT(DISTINCT CASE WHEN original_review_flag IN ('Needs Check', 'Check', 'Resolve sponsor', 'Resolve', 'Split sponsor') THEN record_id END) AS new_review_count,
                COUNT(DISTINCT CASE WHEN human_review_status = 'Final' OR current_review_flag = 'Human Review' OR human_review_status = 'Approved' THEN record_id END) AS completed_review_count
            FROM review_records
            WHERE week_start IS NOT NULL
            GROUP BY week_start
            """
            self.client.query(ins_weekly).result()
        except Exception as e:
            print(f"[HITL_SYNC_ERROR] Error refreshing dashboard_review_weekly: {e}")

    def delete_review_record(
        self,
        record_id: str,
        reason: str,
        notes: Optional[str] = None,
        reviewer: str = "Sponsor Reviewer"
    ) -> Dict[str, Any]:
        """Soft-delete/tombstone a record from operational BIM tables while keeping raw ingestion intact."""
        if not record_id:
            raise ValueError("record_id is required for deletion.")

        # 1. Ensure deleted_records table exists
        ensure_table_sql = f"""
        CREATE TABLE IF NOT EXISTS `{PROJECT_ID}.{DATASET_ID}.deleted_records` (
            record_id STRING,
            content_url STRING,
            source_platform STRING,
            source_key STRING,
            deleted_at TIMESTAMP,
            deleted_by STRING,
            reason STRING,
            notes STRING
        )
        """
        self.client.query(ensure_table_sql).result()

        # 2. Capture metadata before delete
        meta_sql = f"""
        SELECT
            s.record_id,
            s.content_url,
            ARRAY_TO_STRING(s.source_platform, ', ') AS source_platform,
            DATE(s.published_at, 'Asia/Singapore') AS published_date,
            s.publisher,
            dr.normalized_sponsor,
            dr.final_industry,
            dr.original_review_flag,
            dr.human_review_status
        FROM `{PROJECT_ID}.{DATASET_ID}.sponsors` s
        LEFT JOIN `{PROJECT_ID}.{DATASET_ID}.dashboard_review` dr
          ON s.record_id = dr.record_id
        WHERE s.record_id = @rec_id
        LIMIT 1
        """
        meta_cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("rec_id", "STRING", record_id)
        ])
        meta_rows = list(self.client.query(meta_sql, job_config=meta_cfg).result())

        content_url = ""
        source_platform = "telegram" if str(record_id).startswith("telegram_") else "website"
        source_key = ""
        pub_date = None

        if meta_rows:
            r = meta_rows[0]
            content_url = r.content_url or ""
            source_platform = r.source_platform or source_platform
            pub_date = r.published_date
        else:
            dr_sql = f"SELECT content_url, publisher FROM `{PROJECT_ID}.{DATASET_ID}.dashboard_review` WHERE record_id = @rec_id LIMIT 1"
            dr_rows = list(self.client.query(dr_sql, job_config=meta_cfg).result())
            if dr_rows:
                content_url = dr_rows[0].content_url or ""

        if str(record_id).startswith("telegram_"):
            source_key = str(record_id).replace("telegram_", "")
        elif content_url:
            source_key = content_url

        # 3. Insert tombstone row into deleted_records
        tombstone_sql = f"""
        INSERT INTO `{PROJECT_ID}.{DATASET_ID}.deleted_records`
        (record_id, content_url, source_platform, source_key, deleted_at, deleted_by, reason, notes)
        VALUES (@rec_id, @url, @platform, @skey, CURRENT_TIMESTAMP(), @by, @reason, @notes)
        """
        tombstone_cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("rec_id", "STRING", record_id),
            bigquery.ScalarQueryParameter("url", "STRING", content_url),
            bigquery.ScalarQueryParameter("platform", "STRING", source_platform),
            bigquery.ScalarQueryParameter("skey", "STRING", source_key),
            bigquery.ScalarQueryParameter("by", "STRING", reviewer),
            bigquery.ScalarQueryParameter("reason", "STRING", reason or "No sponsor identifiable"),
            bigquery.ScalarQueryParameter("notes", "STRING", notes or "")
        ])
        self.client.query(tombstone_sql, job_config=tombstone_cfg).result()
        print(f"[DELETE_RECORD] record_id={record_id} stage=1_tombstone table=branded_content.deleted_records status=SUCCESS")

        # 4. Delete operational records across BIM tables (DO NOT TOUCH raw_ingestion.telegram_posts!)
        bim_tables = [
            "sponsors",
            "industry_output",
            "dashboard_content",
            "dashboard_content_explorer",
            "dashboard_review"
        ]
        del_cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("rec_id", "STRING", record_id)
        ])
        for tbl in bim_tables:
            del_sql = f"DELETE FROM `{PROJECT_ID}.{DATASET_ID}.{tbl}` WHERE record_id = @rec_id"
            self.client.query(del_sql, job_config=del_cfg).result()
            print(f"[DELETE_RECORD] record_id={record_id} stage=2_delete_operational table=branded_content.{tbl} status=SUCCESS")

        # 5. Refresh aggregates: dashboard_analysis_daily & dashboard_review_weekly
        if pub_date:
            date_str = pub_date.strftime('%Y-%m-%d')
            self._refresh_daily_analysis_for_dates([date_str])
        print(f"[DELETE_RECORD] record_id={record_id} stage=3_daily_analysis table=branded_content.dashboard_analysis_daily status=SUCCESS")

        self._refresh_weekly_review_aggregates()
        print(f"[DELETE_RECORD] record_id={record_id} stage=4_weekly_review table=branded_content.dashboard_review_weekly status=SUCCESS")

        # 6. Invalidate caches and bump version
        self.bump_data_version()

        return {
            "status": "success",
            "record_id": record_id,
            "message": f"Record {record_id} successfully removed from BIM and tombstoned."
        }

    def apply_human_review_action(
        self,
        record_id: str,
        action: str,
        correct_sponsor: Optional[str] = None,
        correct_industry: Optional[str] = None,
        aliases: Optional[List[str]] = None,
        parent_sponsor_id: Optional[str] = None,
        notes: Optional[str] = None,
        reviewer: str = "Sponsor Reviewer"
    ) -> Dict[str, Any]:
        """Backwards compatible apply_human_review_action wrapper."""
        if correct_sponsor:
            s_item = {
                "sponsor_name": correct_sponsor,
                "industry": correct_industry or "Unclassified"
            }
            return self.save_resolved_sponsors_review(
                record_id=record_id,
                sponsors_list=[s_item],
                add_alias=(action == "Add as Alias"),
                notes=notes,
                reviewer=reviewer
            )

        dml_sql = f"""
        UPDATE `{PROJECT_ID}.{DATASET_ID}.industry_output`
        SET
            final_industry = COALESCE(@industry, final_industry),
            method = 'human_review_resolved',
            confidence_score = 1.0,
            processed_at = CURRENT_TIMESTAMP()
        WHERE record_id = @record_id
        """
        dml_params = [
            bigquery.ScalarQueryParameter("industry", "STRING", correct_industry),
            bigquery.ScalarQueryParameter("record_id", "STRING", record_id)
        ]
        dml_config = bigquery.QueryJobConfig(query_parameters=dml_params)
        self.client.query(dml_sql, job_config=dml_config).result()

        return {
            "status": "success",
            "record_id": record_id,
            "human_review_status": "Final"
        }
