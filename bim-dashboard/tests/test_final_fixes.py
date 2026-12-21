import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as dashboard_app
import bigquery_client
import monitoring_service

SGT = timezone(timedelta(hours=8))


def test_monitor_removes_secret_manager_and_kelly_warnings():
    started_sgt = datetime(2026, 11, 16, 0, 5, tzinfo=SGT)
    w_start_sgt = datetime(2026, 11, 9, 0, 0, tzinfo=SGT)
    w_end_sgt = datetime(2026, 11, 16, 0, 0, tzinfo=SGT)
    tel = {
        "pipeline_run_id": "run_test_001",
        "execution_type": "scheduled",
        "apify_token_source": "runtime_env_var",
        "preflight": {"ok": True},
        "bigquery": {"total_bytes_billed": 1024 * 1024 * 100},
        "sources": {
            "Telegram": {
                "source_type": "telegram",
                "status": "SUCCEEDED",
                "raw_items": 10,
                "eligible_sponsored": 10,
                "new_records": 4,
                "updated_records": 6,
                "missing_original_sponsors": 3,
                "cta_matchable_records": 2,
                "post_recovery_missing_sponsors": 1,
            }
        },
        "classifier": {
            "processed_records": 10,
            "usage": {"total_input_tokens": 1000, "total_output_tokens": 200},
            "bigquery": {"total_bytes_billed": 1024 * 1024 * 50},
        },
    }
    raw_runs = [
        {
            "run_id": "run_test_001",
            "mode": "weekly",
            "status": "SUCCESS",
            "started_at": started_sgt.astimezone(timezone.utc),
            "completed_at": (started_sgt + timedelta(minutes=4)).astimezone(timezone.utc),
            "window_start": w_start_sgt.astimezone(timezone.utc),
            "window_end": w_end_sgt.astimezone(timezone.utc),
            "execution_type": "scheduled",
            "workflow_execution_id": "wf_test_001",
            "telemetry_json": json.dumps(tel),
        }
    ]

    with patch.dict("os.environ", {"SECRET_MANAGER_MIGRATION_PENDING": "true"}, clear=False):
        overview = monitoring_service.compute_monitor_overview_from_data(
            raw_runs=raw_runs,
            live_stats={"pending_review_count": 81, "total_retained_records": 960, "dictionary_count": 1783},
            now_utc=(started_sgt + timedelta(hours=1)).astimezone(timezone.utc),
        )

    issue_blob = str(overview.get("issues", [])).lower()
    assert "secret_manager_pending" not in issue_blob
    assert "kelly" not in issue_blob

    tg_src = next(s for s in overview["sources"] if s.get("publisher") == "Telegram" or s.get("source_type") == "telegram")
    assert tg_src["missing_original_sponsors"] == 3
    assert tg_src["cta_matchable_records"] == 2
    assert tg_src["post_recovery_missing_sponsors"] == 1


def test_bigquery_review_summary_and_alias_normalization():
    assert bigquery_client._normalize_match_text("Grab\u2019s  Express!") == bigquery_client._normalize_match_text("Grab's Express!")
    bq_src = (ROOT / "bigquery_client.py").read_text(encoding="utf-8")
    assert "review_unit_key" in bq_src
    assert "COUNT(DISTINCT review_unit_key)" in bq_src


def test_permanent_monitor_nav_and_auth_removal():
    assert not (ROOT / "auth.py").exists()
    assert not (ROOT / "private_monitor").exists()
    assert not (ROOT / "static" / "nav_auth.js").exists()

    client = TestClient(dashboard_app.app)
    for route in ["/", "/review", "/content", "/pipeline-monitor"]:
        res = client.get(route)
        assert res.status_code == 200
        low = res.text.lower()
        assert 'href="/pipeline-monitor"' in low
        assert "vinnie.seah" not in low
        assert "nav_auth.js" not in low
        assert "pm-logout-btn" not in low


def test_conservative_short_alias_suggestion_and_secret_cleanup():
    review_js = (ROOT / "static" / "review.js").read_text(encoding="utf-8")
    assert "rawNorm.replace(/\\s+/g, \"\").length <= 3" in review_js or 'rawNorm.replace(/\\s+/g, "").length <= 3' in review_js

    repo_root = ROOT.parent
    ingestion_deploy = repo_root / "bim-weekly-ingestion" / "deploy" / "deploy.sh"
    if not ingestion_deploy.exists():
        ingestion_deploy = repo_root / "bim-ingestion" / "deploy" / "deploy.sh"
    deploy_sh = ingestion_deploy.read_text(encoding="utf-8")
    assert "secretmanager" not in deploy_sh.lower()
    assert 'SECRET_NAME="APIFY_TOKEN"' not in deploy_sh
    assert "APIFY_API_TOKEN" in deploy_sh


def test_huginn_telemetry_exposure_in_monitor():
    started_sgt = datetime(2026, 11, 16, 0, 5, tzinfo=SGT)
    w_start_sgt = datetime(2026, 11, 9, 0, 0, tzinfo=SGT)
    w_end_sgt = datetime(2026, 11, 16, 0, 0, tzinfo=SGT)
    tel = {
        "pipeline_run_id": "run_hug_001",
        "execution_type": "scheduled",
        "apify_token_source": "runtime_env_var",
        "preflight": {"ok": True},
        "bigquery": {"total_bytes_billed": 1024 * 1024 * 50},
        "huginn_discovery": {
            "enabled": True,
            "status": "DEGRADED",
            "huginn_rows_scanned": 0,
            "monitored_publisher_rows": 0,
            "already_in_bim": 0,
            "absent_from_bim": 0,
            "screened_candidates": 0,
            "confirmed_sponsored": 0,
            "error": "BigQuery read timeout",
        },
        "sources": {},
    }
    raw_runs = [
        {
            "run_id": "run_hug_001",
            "mode": "weekly",
            "status": "SUCCESS",
            "started_at": started_sgt.astimezone(timezone.utc),
            "completed_at": (started_sgt + timedelta(minutes=3)).astimezone(timezone.utc),
            "window_start": w_start_sgt.astimezone(timezone.utc),
            "window_end": w_end_sgt.astimezone(timezone.utc),
            "execution_type": "scheduled",
            "workflow_execution_id": "wf_hug_001",
            "telemetry_json": json.dumps(tel),
        }
    ]
    overview = monitoring_service.compute_monitor_overview_from_data(
        raw_runs=raw_runs,
        live_stats={"pending_review_count": 10, "total_retained_records": 960, "dictionary_count": 1783},
        now_utc=(started_sgt + timedelta(minutes=30)).astimezone(timezone.utc),
    )
    assert overview["huginn_discovery"]["status"] == "DEGRADED"
    bq_stage = next(s for s in overview["stages"] if s["stage_id"] == "bigquery_ingestion")
    assert bq_stage["metrics"]["huginn_discovery"]["status"] == "DEGRADED"
    hug_issues = [i for i in overview.get("issues", []) if i.get("category") == "Supplementary Discovery Degraded"]
    assert len(hug_issues) == 1
    assert hug_issues[0]["severity"] == "warning"


def test_scrollable_dashboard_and_sponsor_hierarchy_integration():
    # Sanitizer defaults and Parent Groups normalization
    assert dashboard_app.sanitize_filters({})["sponsor_view"] == "individual"
    assert dashboard_app.sanitize_filters({"sponsor_view": "parent_groups"})["sponsor_view"] == "parent_groups"
    assert dashboard_app.sanitize_filters({"sponsor_view": "unknown"})["sponsor_view"] == "individual"

    # BigQuery service hierarchy field switching
    ind_id, ind_name = bigquery_client.BigQueryDataService._sponsor_group_fields({"sponsor_view": "individual"})
    grp_id, grp_name = bigquery_client.BigQueryDataService._sponsor_group_fields({"sponsor_view": "parent_groups"})
    assert "resolved_sponsor_id" in ind_id and "reporting_group_id" not in ind_id
    assert "reporting_group_id" in grp_id and "reporting_group_name" in grp_name

    # SQL guarantees all 22 industries (no LIMIT 10) & all publishers & distinct record counts
    bq_src = (ROOT / "bigquery_client.py").read_text(encoding="utf-8")
    assert "dictionary_industries AS" in bq_src
    assert "LIMIT 10" not in bq_src.split("def get_industry_analysis")[1].split("def get_company_spotlight")[0]
    assert "monitored_pubs AS" in bq_src

    # UI elements & non-truncated heatmaps / scrollable CSS
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    content_html = (ROOT / "static" / "content.html").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")

    assert 'id="filter-sponsor-view"' in index_html
    assert 'id="competitor-top-companies-list"' in index_html
    assert 'id="exp-sponsor-view"' in content_html
    assert "slice(0, 8)" not in app_js
    assert "slice(0, 6)" not in app_js
    assert "spotlight-hierarchy-band" in app_js
    assert "heatmap-sticky-corner" in style_css
    assert "max-height: 380px" in style_css


def test_favicon_typography_crossmarket_and_always_visible_huginn():
    client = TestClient(dashboard_app.app)
    fav = client.get("/favicon.ico")
    assert fav.status_code == 200
    assert "icon" in fav.headers.get("content-type", "")

    svg_fav = client.get("/static/favicon.svg")
    assert svg_fav.status_code == 200
    assert "svg" in svg_fav.headers.get("content-type", "")
    assert "#0C0E1A" in svg_fav.text
    assert "#FF5A00" in svg_fav.text
    assert "<text" not in svg_fav.text

    for png_path in ["/static/favicon-32x32.png", "/static/favicon-16x16.png", "/static/apple-touch-icon.png"]:
        p_res = client.get(png_path)
        assert p_res.status_code == 200
        assert p_res.headers.get("content-type", "").startswith("image/png")

    for route in ["/", "/review", "/content", "/pipeline-monitor"]:
        resp = client.get(route)
        assert resp.status_code == 200
        assert "<title>BIM</title>" in resp.text
        assert f'href="/static/favicon.svg?v={dashboard_app.BUILD_VERSION}"' in resp.text
        assert f'href="/static/favicon-32x32.png?v={dashboard_app.BUILD_VERSION}"' in resp.text
        assert f'href="/static/favicon-16x16.png?v={dashboard_app.BUILD_VERSION}"' in resp.text
        assert f'href="/favicon.ico?v={dashboard_app.BUILD_VERSION}"' in resp.text
        assert f"v={dashboard_app.BUILD_VERSION}" in resp.text

    style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
    assert "--font-sans:" in style_css
    assert "minmax(0, 1.62fr) minmax(0, 1fr)" in style_css
    assert ".heatmap-matrix-ind" in style_css
    assert "table-layout: fixed;" in style_css

    pm_html = (ROOT / "static" / "pipeline_monitor.html").read_text(encoding="utf-8")
    assert 'id="pm-sidebar-huginn"' in pm_html
    assert 'id="pm-huginn-card"' not in pm_html
    assert 'id="pm-service-cost-tbody"' in pm_html

    # Pre-Huginn run must report PENDING with has_telemetry=False and None counts (no fake zeros)
    started_sgt = datetime(2026, 11, 16, 0, 5, tzinfo=SGT)
    raw_no_huginn = [
        {
            "run_id": "run_pre_hug",
            "mode": "weekly",
            "status": "SUCCESS",
            "started_at": started_sgt.astimezone(timezone.utc),
            "completed_at": (started_sgt + timedelta(minutes=2)).astimezone(timezone.utc),
            "window_start": (started_sgt - timedelta(days=7)).astimezone(timezone.utc),
            "window_end": started_sgt.astimezone(timezone.utc),
            "execution_type": "scheduled",
            "telemetry_json": json.dumps({"pipeline_run_id": "run_pre_hug", "sources": {}}),
        }
    ]
    ov_pending = monitoring_service.compute_monitor_overview_from_data(
        raw_runs=raw_no_huginn,
        live_stats={"pending_review_count": 5, "total_retained_records": 960, "dictionary_count": 1783},
        now_utc=(started_sgt + timedelta(hours=1)).astimezone(timezone.utc),
    )
    hd_pending = ov_pending["huginn_discovery"]
    assert hd_pending["has_telemetry"] is False
    assert hd_pending["status"] in ("SKIPPED", "PENDING")
    assert hd_pending["huginn_rows_scanned"] is None

    # Active Huginn run computes attributable BQ scan cost accurately
    raw_with_huginn = [
        {
            "run_id": "run_with_hug",
            "mode": "weekly",
            "status": "SUCCESS",
            "started_at": started_sgt.astimezone(timezone.utc),
            "completed_at": (started_sgt + timedelta(minutes=2)).astimezone(timezone.utc),
            "window_start": (started_sgt - timedelta(days=7)).astimezone(timezone.utc),
            "window_end": started_sgt.astimezone(timezone.utc),
            "execution_type": "scheduled",
            "telemetry_json": json.dumps(
                {
                    "pipeline_run_id": "run_with_hug",
                    "sources": {},
                    "huginn_discovery": {
                        "enabled": True,
                        "status": "SUCCESS",
                        "huginn_rows_scanned": 420,
                        "confirmed_sponsored": 7,
                        "social_links_matched": 115,
                        "social_attributed_records": 3,
                        "bq_bytes_billed": 10 * 1024 * 1024,
                        "bq_query_count": 2,
                    },
                }
            ),
        }
    ]
    ov_active = monitoring_service.compute_monitor_overview_from_data(
        raw_runs=raw_with_huginn,
        live_stats={"pending_review_count": 5, "total_retained_records": 967, "dictionary_count": 1783},
        now_utc=(started_sgt + timedelta(hours=1)).astimezone(timezone.utc),
    )
    hd_active = ov_active["huginn_discovery"]
    assert hd_active["has_telemetry"] is True
    assert hd_active["confirmed_sponsored"] == 7
    assert hd_active["social_links_matched"] == 115
    assert isinstance(hd_active["attributable_bq_usd"], float)
    assert hd_active["attributable_bq_usd"] > 0
    bq_rows = [
        r for r in ov_active["costs"]["service_breakdown"] if "BigQuery Query Scans" in r["service"]
    ]
    assert len(bq_rows) == 1
    assert bq_rows[0]["basis_type"] == "estimated"
    assert bq_rows[0]["latest_run_usd"] >= hd_active["attributable_bq_usd"]
    assert not any("GCP Invoice" in r["service"] for r in ov_active["costs"]["service_breakdown"])


def test_human_review_lifecycle_aliases_and_hierarchy_contracts():
    import types
    import pytest
    from fastapi.testclient import TestClient

    client = TestClient(dashboard_app.app)

    # 1. Hierarchy validation & update contracts (mocked BigQuery client)
    svc = bigquery_client.BigQueryDataService.__new__(bigquery_client.BigQueryDataService)
    svc.invalidate_dictionary_cache = lambda: None
    svc.bump_data_version = lambda: None
    svc.get_dictionary_entries = lambda force_refresh=False: [
        {
            "sponsor_id": "SP0100",
            "true_name": "Parent Corp",
            "primary_industry": "Finance",
            "aliases": "Parent Co",
            "aliases_list": ["Parent Co"],
            "is_event": False,
            "subsumed_under_id": None,
            "parent_sponsor_id": None,
            "parent_sponsor_name": None,
        },
        {
            "sponsor_id": "SP0101",
            "true_name": "Child Brand",
            "primary_industry": "Technology",
            "aliases": "ChildB",
            "aliases_list": ["ChildB"],
            "is_event": False,
            "subsumed_under_id": "SP0100",
            "parent_sponsor_id": "SP0100",
            "parent_sponsor_name": "Parent Corp",
        },
        {
            "sponsor_id": "SP0102",
            "true_name": "GrandChild Brand",
            "primary_industry": "Lifestyle",
            "aliases": "",
            "aliases_list": [],
            "is_event": True,
            "subsumed_under_id": "SP0101",
            "parent_sponsor_id": "SP0101",
            "parent_sponsor_name": "Child Brand",
        },
        {
            "sponsor_id": "SP0103",
            "true_name": "Unrelated Short",
            "primary_industry": "Education",
            "aliases": "SEI",
            "aliases_list": ["SEI"],
            "is_event": False,
            "subsumed_under_id": None,
            "parent_sponsor_id": None,
            "parent_sponsor_name": None,
        },
    ]

    executed_queries = []

    class _DummyResult:
        def __init__(self, rows):
            self._rows = rows

        def result(self):
            return self._rows

    class _DummyClient:
        def query(self, sql, job_config=None):
            executed_queries.append((sql, job_config))
            if "SELECT sponsor_id, true_name, subsumed_under_id FROM" in sql:
                return _DummyResult([
                    types.SimpleNamespace(sponsor_id="SP0100", true_name="Parent Corp", subsumed_under_id=None),
                    types.SimpleNamespace(sponsor_id="SP0101", true_name="Child Brand", subsumed_under_id="SP0100"),
                    types.SimpleNamespace(sponsor_id="SP0102", true_name="GrandChild Brand", subsumed_under_id="SP0101"),
                    types.SimpleNamespace(sponsor_id="SP0103", true_name="Unrelated Short", subsumed_under_id=None),
                ])
            return _DummyResult([])

    svc.client = _DummyClient()

    # Valid assignment succeeds and returns parent name/id without touching other columns
    pid, pname = svc._validate_hierarchy_assignment("SP0103", "SP0100")
    assert pid == "SP0100" and pname == "Parent Corp"

    # Self-parenting rejected
    with pytest.raises(ValueError, match="own parent"):
        svc._validate_hierarchy_assignment("SP0100", "SP0100")

    # Nonexistent parent rejected
    with pytest.raises(ValueError, match="not found"):
        svc._validate_hierarchy_assignment("SP0103", "SP9999")

    # Circular hierarchy (SP0100 -> SP0102 -> SP0101 -> SP0100) rejected
    with pytest.raises(ValueError, match="[Cc]ircular"):
        svc._validate_hierarchy_assignment("SP0100", "SP0102")

    # Omitting parent preserves existing parent (no DML executed)
    executed_queries.clear()
    kept_pid, kept_pname = svc._apply_hierarchy_update("SP0101", parent_sponsor_id=None, clear_parent=False, existing_parent_id="SP0100")
    assert kept_pid == "SP0100" and kept_pname == "Parent Corp"
    assert executed_queries == []

    # Explicit clear_parent clears subsumed_under_id
    clr_pid, clr_pname = svc._apply_hierarchy_update("SP0101", parent_sponsor_id=None, clear_parent=True, existing_parent_id="SP0100")
    assert clr_pid is None and clr_pname is None
    assert any("SET subsumed_under_id = CAST(NULL AS STRING)" in q[0] for q in executed_queries)

    # Search sponsors surfaces parent_sponsor_id & parent_sponsor_name
    hits = svc.search_sponsors("Child")
    child_hit = next(h for h in hits if h["sponsor_id"] == "SP0101")
    assert child_hit["parent_sponsor_id"] == "SP0100"
    assert child_hit["parent_sponsor_name"] == "Parent Corp"
    assert child_hit["subsumed_under_id"] == "SP0100"

    # API /api/review/save-resolution surfaces 400 on circular/invalid hierarchy
    orig_save = dashboard_app.bq_service.save_resolved_sponsors_review
    try:
        def _fake_save(**kwargs):
            raise ValueError("Circular hierarchy detected")

        dashboard_app.bq_service.save_resolved_sponsors_review = _fake_save
        bad_resp = client.post(
            "/api/review/save-resolution",
            json={
                "record_id": "rec_test_1",
                "sponsors_list": [{"sponsor_name": "Parent Corp", "industry": "Finance", "parent_sponsor_id": "SP0102"}],
            },
        )
        assert bad_resp.status_code == 400
        assert "Circular hierarchy" in bad_resp.json()["detail"]
    finally:
        dashboard_app.bq_service.save_resolved_sponsors_review = orig_save

    # 2. Verify SQL transition & cache & alias guard logic in source
    bq_src = (ROOT / "bigquery_client.py").read_text(encoding="utf-8")
    assert "current_review_flag = 'Done'" in bq_src
    assert "'No Review',\n          @method," in bq_src
    assert '"review_flag": "Done"' in bq_src
    assert '"current_review_flag": "Done"' in bq_src
    assert "human_review_status != 'Final'" in bq_src
    assert "current_review_flag != 'Done'" in bq_src
    assert "_DICT_LAST_CHECK = 0.0" not in bq_src
    assert 'len(re.sub(r"\\s+", "", c_norm)) <= 3' in bq_src

    mon_src = (ROOT / "monitoring_service.py").read_text(encoding="utf-8")
    assert "s.review_status = 'Pending'" in mon_src
    assert "s.review_status = 'Completed'" in mon_src

    # 3. Verify Human Review UI & dead-code cleanup
    review_js = (ROOT / "static" / "review.js").read_text(encoding="utf-8")
    assert "ak.length <= 3" in review_js
    assert "+ Add Hierarchy" in review_js
    assert "triggerHierarchySearch" in review_js
    assert "btn-close-confirm" in review_js
    assert "btn-cancel-confirm" in review_js
    assert "resData.resolved_sponsors" in review_js
    assert "parent_sponsor_id" in review_js
    assert "clear_parent" in review_js
    assert "detailModal" not in review_js
    assert "actionModal" not in review_js
    assert "openDetailModal" not in review_js
    assert "openActionModal" not in review_js

    review_html = (ROOT / "static" / "review.html").read_text(encoding="utf-8")
    assert f"review.js?v={dashboard_app.BUILD_VERSION}" in review_html
    assert 'id="toast-notification"' not in review_html

    style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
    assert ".btn-show-add-hierarchy" in style_css
    assert ".row-hierarchy-pill" in style_css
    assert ".btn-add-staged-alias" not in style_css


def test_review_queue_done_filter_overrides_outstanding_default():
    import types
    import bigquery_client

    svc = object.__new__(bigquery_client.BigQueryDataService)
    svc.project_id = "asiaone-generative-ai"
    svc._ensure_dictionary_loaded = lambda force=False: None
    svc._ensure_dictionary_current = lambda force=False: False
    svc._ensure_review_summary_lookup = lambda: None
    svc._dictionary_rows = []
    svc._dictionary_by_norm = {}
    svc._dictionary_by_id = {}
    svc._alias_lookup = {}
    svc._review_summary_by_key = {}
    svc.get_dictionary_entries = lambda: []

    captured_sql = []

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def result(self):
            return self._rows

    class _FakeClient:
        def query(self, sql, job_config=None):
            captured_sql.append(sql)
            if "WITH filtered AS" in sql:
                return _FakeResult([])
            if "COUNT(DISTINCT" in sql:
                return _FakeResult([types.SimpleNamespace(total=82, outstanding_count=82)])
            return _FakeResult([types.SimpleNamespace(cnt=0, total=0)])

    svc.client = _FakeClient()

    # Selecting Review Flag: Done while Status defaults to Outstanding must NOT apply Pending exclusion
    svc.get_review_queue(status="Outstanding", review_flag="Done")
    assert captured_sql, "Expected get_review_queue to query BigQuery"
    done_filtered_cte = captured_sql[0].split("human_sponsors AS")[0]
    assert "s.review_status = 'Completed'" in done_filtered_cte
    assert "s.review_status = 'Pending'" not in done_filtered_cte

    # Selecting Status: Completed + Review Flag: Resolve filters original_review_flag without != Done exclusion
    captured_sql.clear()
    svc.get_review_queue(status="Completed", review_flag="Resolve")
    resolved_filtered_cte = captured_sql[0].split("human_sponsors AS")[0]
    assert "io.review_flag = @review_flag" in resolved_filtered_cte
    assert "s.review_status = 'Pending'" not in resolved_filtered_cte

    review_js = (ROOT / "static" / "review.js").read_text(encoding="utf-8")
    assert '(currentReviewFlag === "Done" || currentReviewFlag === "Completed") && currentStatus === "Outstanding"' in review_js
    assert 'if (!inlineAliasInp || !document.body.contains(inlineAliasInp)) return;' in review_js


