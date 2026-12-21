"""Comprehensive unit and endpoint tests for BIM Pipeline Monitor."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

DASH_ROOT = Path(__file__).resolve().parents[1]
if str(DASH_ROOT) not in sys.path:
    sys.path.insert(0, str(DASH_ROOT))

import app as dash_app  # noqa: E402
from monitoring_config import EXPECTED_SOURCES  # noqa: E402
from monitoring_service import compute_monitor_overview_from_data  # noqa: E402

SGT = timezone(timedelta(hours=8))


def _make_run(
    run_id: str,
    started_sgt: datetime,
    *,
    status: str = "SUCCESS",
    exec_type: str = "scheduled",
    asiaone_elig: int = 10,
    cna_elig: int = 5,
    cna_raw: int | None = None,
    cna_status: str = "SUCCEEDED",
    cna_usage: float | None = 0.12,
    missing_sponsors: int = 0,
    invalid_dates: int = 0,
    window_days_back: int = 7,
    clf_methods: dict[str, int] | None = None,
    gemini_usage: dict | None = None,
) -> dict:
    w_end_sgt = started_sgt.replace(hour=0, minute=0, second=0, microsecond=0)
    w_start_sgt = w_end_sgt - timedelta(days=window_days_back)
    sources = {}
    for cfg in EXPECTED_SOURCES:
        pub = cfg["publisher"]
        elig = asiaone_elig if pub == "AsiaOne" else (cna_elig if pub == "CNA" else 4)
        raw_cnt = cna_raw if (pub == "CNA" and cna_raw is not None) else max(elig, 5 if pub == "AsiaOne" else elig)
        st = cna_status if pub == "CNA" else "SUCCEEDED"
        if st == "SUCCEEDED" and elig == 0:
            st = "SUCCEEDED_ZERO"
        sources[pub] = {
            "source_type": cfg["source_type"],
            "status": st,
            "raw_items": raw_cnt,
            "parsed_items": elig,
            "eligible_sponsored": elig,
            "new_records": elig,
            "updated_records": 0,
            "unchanged_records": 0,
            "duplicates": 0,
            "filtered_rejected": 0,
            "invalid_dates": invalid_dates if pub == "CNA" else 0,
            "outside_window": 0,
            "missing_titles": 0,
            "missing_urls": 0,
            "missing_original_sponsors": missing_sponsors if pub == "CNA" else 0,
            "usage_usd": cna_usage if pub == "CNA" else 0.10,
            "duration_s": 10.0,
        }
    tel = {
        "schema_version": "2.5",
        "ingestion": {
            "pipeline_run_id": run_id,
            "duration_s": 120.0,
            "bigquery": {"query_count": 4, "bytes_processed": 1048576, "bytes_billed": 1048576},
        },
        "sources": sources,
    }
    if clf_methods is not None or gemini_usage is not None:
        m = clf_methods or {"Tier 2: Safe Exact Match": 15, "Tier 4: Guarded RapidFuzz": 2}
        total_out = sum(m.values())
        tel["classifier"] = {
            "engine": "BIMV22Matcher",
            "gemini_model": "gemini-2.5-flash",
            "status": "completed",
            "records": {"processed": total_out, "output_rows": total_out, "review_flagged": 2, "no_review": total_out - 2},
            "method_counts": m,
            "unexpected_legacy_methods": [k for k in m if k in {"stage1_exact", "stage3_assigned", "blank_sponsor"}],
            "gemini_usage": gemini_usage or {},
            "bigquery": {"query_count": 3, "bytes_processed": 524288, "bytes_billed": 524288},
        }
    return {
        "pipeline_run_id": run_id,
        "mode": "weekly",
        "status": status,
        "started_at": started_sgt.astimezone(timezone.utc),
        "completed_at": (started_sgt + timedelta(minutes=6)).astimezone(timezone.utc),
        "window_start": w_start_sgt.astimezone(timezone.utc),
        "window_end": w_end_sgt.astimezone(timezone.utc),
        "execution_type": exec_type,
        "workflow_execution_id": "wf_sched" if exec_type == "scheduled" else None,
        "telemetry_json": json.dumps(tel),
    }


def test_missed_monday_run_past_grace_triggers_critical_anomaly():
    now_sgt = datetime(2026, 11, 23, 5, 0, tzinfo=SGT)  # Monday 05:00 SGT (past 03:00 SGT grace)
    prev_run = _make_run("r_prev", datetime(2026, 11, 16, 0, 5, tzinfo=SGT))
    out = compute_monitor_overview_from_data(
        raw_runs=[prev_run],
        live_stats={"pending_review_count": 5, "total_retained_records": 900, "dictionary_count": 1783},
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    assert out["overview"]["schedule"]["missed_unrecovered"] is True
    assert any(i["category"] == "Schedule Missed" and i["severity"] == "critical" for i in out["issues"])


def test_missed_monday_recovered_by_manual_backfill_shows_recovery():
    now_sgt = datetime(2026, 11, 16, 14, 0, tzinfo=SGT)  # Monday 14:00 SGT after backfill
    # Scheduled run at 00:00 SGT never succeeded; manual backfill ran at 11:21 SGT for Nov 9-15
    bf_start = datetime(2026, 11, 16, 11, 21, tzinfo=SGT)
    bf_run = _make_run("run_20261116_032125_96888c16", bf_start, exec_type="manual_backfill")
    out = compute_monitor_overview_from_data(
        raw_runs=[bf_run],
        live_stats={"pending_review_count": 4, "total_retained_records": 979, "dictionary_count": 1783},
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    sch = out["overview"]["schedule"]
    assert sch["missed_unrecovered"] is False
    assert sch["missed_but_recovered"] is True
    assert sch["covering_backfill_id"] == "run_20261116_032125_96888c16"
    recovered_issue = next(i for i in out["issues"] if i["category"] == "Backfill Recovered")
    assert recovered_issue["severity"] == "info"
    assert recovered_issue["actionable"] is False
    # Resolved backfill recovery alone must not degrade overall health or enter active issues count
    assert out["overview"]["actionable_issue_count"] == 0
    assert out["overview"]["overall_health"] == "Healthy"


def test_volume_drop_zero_source_extraction_date_and_legacy_classifier_anomalies():
    now_sgt = datetime(2026, 11, 23, 2, 0, tzinfo=SGT)
    # 4 healthy prior weeks for CNA median = 6
    history = [
        _make_run(f"r_hist_{k}", datetime(2026, 11, 16, 0, 5, tzinfo=SGT) - timedelta(days=7 * k), cna_elig=6)
        for k in range(1, 5)
    ]
    latest = _make_run(
        "r_latest",
        datetime(2026, 11, 23, 0, 5, tzinfo=SGT),
        cna_elig=0,
        cna_raw=10,
        cna_status="SUCCEEDED_ZERO",
        cna_usage=None,
        invalid_dates=3,  # >=20% on 5+ raw items
        clf_methods={"stage3_assigned": 4, "Tier 2: Safe Exact Match": 2},
        gemini_usage={
            "gemini_calls": 2,
            "grounded_research_calls": 2,
            "grounding_search_queries": 4,
            "grounded_prompts_billed": 1,
            "input_tokens": 1000,
            "output_tokens": 500,
            "thinking_tokens": 200,
            "cached_tokens": 100,
        },
    )
    out = compute_monitor_overview_from_data(
        raw_runs=[latest] + history,
        live_stats={"pending_review_count": 10, "total_retained_records": 990, "dictionary_count": 1783},
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    cats = {i["category"] for i in out["issues"]}
    assert "Zero-Record Drop" in cats
    assert "Date Parsing" in cats
    assert "Classifier Regression" in cats
    # AsiaOne pinned first and all 11 sources present
    assert out["sources"][0]["publisher"] == "AsiaOne"
    assert out["sources"][0]["is_asiaone"] is True
    assert len(out["sources"]) == 11
    # Partial Apify cost honestly labeled when CNA usage_usd is None
    assert out["overview"]["latest_run_cost"]["apify_basis"] == "partial"
    assert out["overview"]["latest_run_cost"]["gemini"]["grounded_prompts_billed"] == 1
    assert out["overview"]["latest_run_cost"]["gemini"]["estimated_billable_grounding_usd"] == 0.0
    assert out["overview"]["latest_run_cost"]["gemini"]["gross_grounding_usd"] == 0.035


def test_open_pipeline_monitor_routes_navigation_and_secret_safety():
    client = TestClient(dash_app.app)

    # 1. All BIM pages return 200 without auth and expose permanent Pipeline Monitor nav
    for path in ["/", "/review", "/content", "/pipeline-monitor"]:
        res = client.get(path)
        assert res.status_code == 200
        low = res.text.lower()
        assert 'href="/pipeline-monitor"' in low
        assert "pipeline monitor" in low
        assert "nav_auth.js" not in low
        assert "vinnie.seah" not in low
        assert "sign out" not in low
        assert "/api/auth" not in low

    # 2. Static Pipeline Monitor JS is served directly via /static
    js_res = client.get("/static/pipeline_monitor.js")
    assert js_res.status_code == 200
    assert "/api/monitor/overview" in js_res.text
    assert "/api/auth" not in js_res.text

    # 3. Removed auth/private routes return 404
    for removed in ["/api/auth/me", "/api/auth/google-session", "/pipeline-monitor/app.js"]:
        assert client.get(removed).status_code == 404

    # 4. Monitor API returns read-only telemetry without auth and never leaks secrets
    fake_payload = compute_monitor_overview_from_data(raw_runs=[], live_stats={"pending_review_count": 0})
    with patch("app.fetch_monitor_overview", return_value=fake_payload), patch.dict(
        "os.environ", {"APIFY_API_TOKEN": "apify_secret_sentinel_value"}, clear=False
    ):
        api_ok = client.get("/api/monitor/overview")
        assert api_ok.status_code == 200
        assert len(api_ok.json()["sources"]) == 11
        assert "apify_secret_sentinel_value" not in api_ok.text

    # 5. Errors on /api/monitor/overview are sanitized (raw exception message not leaked)
    with patch("app.fetch_monitor_overview", side_effect=RuntimeError("apify_token=SECRET_XYZ")):
        api_err = client.get("/api/monitor/overview")
        assert api_err.status_code == 500
        assert "SECRET_XYZ" not in api_err.text
        assert api_err.json()["detail"] == "Failed to load pipeline monitor overview."


def test_volume_drop_extraction_quality_and_high_review_workload():
    now_sgt = datetime(2026, 11, 23, 2, 0, tzinfo=SGT)
    history = [
        _make_run(f"r_hist_{k}", datetime(2026, 11, 16, 0, 5, tzinfo=SGT) - timedelta(days=7 * k), cna_elig=10)
        for k in range(1, 5)
    ]
    # CNA drops from 10 median to 3 (<= 50%) and has 3/5 missing sponsors on another check (or use cna_elig=5? test drop at 5/10!)
    latest = _make_run(
        "r_drop",
        datetime(2026, 11, 23, 0, 5, tzinfo=SGT),
        cna_elig=5,  # 50% of 10 median -> Volume Drop AND >=5 records with 2 missing sponsors -> Extraction Quality!
        missing_sponsors=2,
        clf_methods={
            "Tier 2: Safe Exact Match": 4,
            "Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)": 4,
            "Tier 6: Grounded Gemini New Entity": 4,
        },
    )
    # In _make_run clf helper review_flagged = 2; override processed vs review_flagged via raw dict directly
    tel = json.loads(latest["telemetry_json"])
    tel["classifier"]["records"]["review_flagged"] = 8  # 8/12 = 67% > 40%
    latest["telemetry_json"] = json.dumps(tel)

    out = compute_monitor_overview_from_data(
        raw_runs=[latest] + history,
        live_stats={"pending_review_count": 12, "total_retained_records": 990, "dictionary_count": 1783},
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    cats = {i["category"] for i in out["issues"]}
    assert "Volume Drop" in cats
    assert "Extraction Quality" in cats
    assert "High Review Workload" in cats


def test_review_quality_breakdown_and_aspirational_target():
    now_sgt = datetime(2026, 11, 23, 2, 0, tzinfo=SGT)
    run = _make_run(
        "r_rq",
        datetime(2026, 11, 23, 0, 5, tzinfo=SGT),
        clf_methods={
            "Tier 2: Safe Exact Match": 30,
            "Tier 6: Grounded Gemini New Entity": 4,
            "Missing Disclosure: Confirmed Ad (No Identifiable Sponsor)": 1,
        },
    )
    tel = json.loads(run["telemetry_json"])
    tel["classifier"]["records"]["review_flagged"] = 5
    tel["classifier"]["records"]["no_review"] = 30
    tel["classifier"]["review_reason_breakdown"] = {
        "genuine_new_sponsor": 4,
        "missing_original_sponsor": 1,
        "missing_sponsorship_evidence": 0,
        "existing_matching_difficulty": 0,
        "ambiguous_identity": 0,
        "gemini_or_grounding_failure": 0,
    }
    tel["classifier"]["by_publisher"] = {
        "Mothership": {"records": 10, "output_rows": 10, "no_review": 7, "review_flagged": 3, "original_missing_sponsor": 2},
        "AsiaOne": {"records": 5, "output_rows": 5, "no_review": 5, "review_flagged": 0, "original_missing_sponsor": 0},
    }
    run["telemetry_json"] = json.dumps(tel)

    out = compute_monitor_overview_from_data(
        raw_runs=[run],
        live_stats={"pending_review_count": 5, "total_retained_records": 990, "dictionary_count": 1783},
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    rq = out["review_quality"]
    assert rq["target_low_pct"] == 5.0
    assert rq["target_high_pct"] == 10.0
    assert rq["review_rate_pct"] == 14.3
    assert rq["within_target"] is False
    assert rq["by_publisher"][0]["publisher"] == "AsiaOne"
    assert rq["by_publisher"][1]["extraction_failure_rate_pct"] == 20.0
    reasons = {r["key"]: r["count"] for r in rq["reasons"]}
    assert reasons["genuine_new_sponsor"] == 4
    assert reasons["missing_original_sponsor"] == 1


def test_apify_preflight_failure_blocks_downstream_stages_without_breaking_live_dashboard():
    now_sgt = datetime(2026, 11, 23, 1, 0, tzinfo=SGT)
    failed_run = {
        "pipeline_run_id": "run_preflight_fail",
        "mode": "weekly",
        "status": "FAILED",
        "started_at": now_sgt.astimezone(timezone.utc),
        "completed_at": (now_sgt + timedelta(minutes=1)).astimezone(timezone.utc),
        "window_start": (now_sgt - timedelta(days=7)).astimezone(timezone.utc),
        "window_end": now_sgt.astimezone(timezone.utc),
        "execution_type": "scheduled",
        "error_message": "Apify preflight failed: 401 Unauthorized apify_api_SECRET12345",
        "telemetry_json": json.dumps({"schema_version": "2.5", "ingestion": {"preflight_ok": False}}),
    }
    out = compute_monitor_overview_from_data(
        raw_runs=[failed_run],
        live_stats={
            "pending_review_count": 3,
            "total_retained_records": 980,
            "dictionary_count": 1783,
            "latest_retained_published_at": (now_sgt - timedelta(days=1)).astimezone(timezone.utc),
        },
        now_utc=now_sgt.astimezone(timezone.utc),
    )
    by_id = {s["stage_id"]: s for s in out["stages"]}
    assert by_id["apify_preflight"]["status"] == "FAIL"
    assert by_id["source_scrapers"]["status"] == "BLOCKED"
    assert by_id["bigquery_ingestion"]["status"] == "BLOCKED"
    assert by_id["classifier"]["status"] == "BLOCKED"
    assert by_id["review_routing"]["status"] == "BLOCKED"
    assert by_id["dashboard_availability"]["status"] == "PASS"
    # Secret pattern sanitized out of normalized error_message & issues
    assert "SECRET12345" not in json.dumps(out)
    assert any(i["stage_id"] == "apify_preflight" and i["severity"] == "critical" for i in out["issues"])


def test_unknown_legacy_classifier_state_standalone_clf_run_and_live_backlog_separation():
    now_sgt = datetime(2026, 11, 16, 16, 0, tzinfo=SGT)
    ing_run = _make_run("run_20261116_backfill", datetime(2026, 11, 16, 11, 21, tzinfo=SGT), exec_type="manual_backfill")
    clf_only_run = {
        "pipeline_run_id": "clf_standalone_1",
        "mode": "classifier_only",
        "status": "SUCCESS",
        "started_at": datetime(2026, 11, 16, 14, 56, tzinfo=SGT).astimezone(timezone.utc),
        "completed_at": datetime(2026, 11, 16, 14, 57, tzinfo=SGT).astimezone(timezone.utc),
        "execution_type": "manual_classifier",
        "telemetry_json": json.dumps(
            {
                "classifier": {
                    "engine": "BIMV22Matcher",
                    "gemini_model": "gemini-2.5-flash",
                    "status": "completed",
                    "duration_s": 30.0,
                    "records": {
                        "processed": 2,
                        "output_rows": 2,
                        "review_flagged": 1,
                        "no_review": 1,
                        "routed_to_dashboard_review": 1,
                    },
                    "method_counts": {"Tier 2: Safe Exact Match": 1, "Tier 6: Grounded Gemini New Entity": 1},
                    "gemini_usage": {"gemini_calls": 2, "grounded_research_calls": 1, "failed_calls": 0, "input_tokens": 500, "output_tokens": 200},
                }
            }
        ),
    }

    out = compute_monitor_overview_from_data(
        raw_runs=[clf_only_run, ing_run],
        live_stats={
            "pending_review_count": 42,
            "completed_review_count": 88,
            "oldest_pending_review_at": datetime(2026, 11, 10, 9, 0, tzinfo=SGT).astimezone(timezone.utc),
            "latest_retained_published_at": datetime(2026, 11, 1, 9, 0, tzinfo=SGT).astimezone(timezone.utc),  # > 9 days stale
            "total_retained_records": 979,
            "dictionary_count": 1783,
        },
        now_utc=now_sgt.astimezone(timezone.utc),
    )

    # Defaults to latest ingestion run without mis-attributing an unrelated later micro classifier run (3.5h later, 2 rows)
    assert out["overview"]["selected_run_id"] == "run_20261116_backfill"
    assert out["overview"]["latest_classifier_run_id"] == "clf_standalone_1"
    assert out["classifier"]["attribution"] == "unavailable"

    by_id = {s["stage_id"]: s for s in out["stages"]}
    assert by_id["classifier"]["status"] == "UNKNOWN"
    assert by_id["review_routing"]["status"] == "UNKNOWN"
    assert by_id["review_routing"]["metrics"]["live_pending_count"] == 42
    assert by_id["review_routing"]["metrics"]["live_backlog_info"] is True
    assert by_id["review_routing"]["metrics"]["live_backlog_warning"] is False
    assert by_id["dashboard_availability"]["status"] == "WARN"  # data freshness lag (>9d) while live

    # Run Grid distinguishes SKIPPED (not part of standalone classifier run), NA (live-only check), and historical UNKNOWN
    clf_grid_row = next(r for r in out["runs"] if r["pipeline_run_id"] == "clf_standalone_1")
    clf_grid_stages = {s["stage_id"]: s for s in clf_grid_row["stages"]}
    assert clf_grid_row["logs_applicable"] is True
    assert clf_grid_row["show_in_selector"] is False
    assert clf_grid_stages["apify_preflight"]["status"] == "SKIPPED"
    assert clf_grid_stages["source_scrapers"]["status"] == "SKIPPED"
    assert clf_grid_stages["bigquery_ingestion"]["status"] == "SKIPPED"
    assert clf_grid_stages["classifier"]["status"] == "PASS"
    assert clf_grid_stages["review_routing"]["metrics"]["historical_routed"] == 1
    assert clf_grid_stages["dashboard_availability"]["status"] == "NA"

    # Historical ingestion backfill row keeps historical execution-specific UNKNOWN classifier state & logs_applicable=False
    ing_grid_row = next(r for r in out["runs"] if r["pipeline_run_id"] == "run_20261116_backfill")
    ing_grid_stages = {s["stage_id"]: s for s in ing_grid_row["stages"]}
    assert ing_grid_row["logs_applicable"] is False
    assert ing_grid_row["show_in_selector"] is True
    assert ing_grid_stages["classifier"]["status"] == "UNKNOWN"
    assert ing_grid_stages["trigger"]["duration_s"] is None
    assert ing_grid_stages["source_scrapers"]["duration_s"] is None
    assert ing_grid_stages["dashboard_availability"]["status"] == "NA"

    # Non-actionable info review backlog + stale dashboard triggers dashboard warning, not review backlog warning
    assert out["overview"]["default_focus_stage_id"] == "dashboard_availability"
    assert out["overview"]["actionable_issue_count"] == 1
    assert len(out["charts"]["apify_trend"]["labels"]) >= 1
    assert all(v >= 0 for v in out["charts"]["apify_trend"]["apify_actual_usd"])

    # Costs and simplified service breakdown (consolidated BQ, no unavailable GCP invoice noise row)
    assert out["costs"]["gcp_billing"]["export_configured"] is False
    assert out["costs"]["gcp_billing"]["status"] == "unavailable_no_export"
    bases = {row["service"]: row["basis_type"] for row in out["costs"]["service_breakdown"]}
    assert bases["Apify Actors & Scrapers (11 Sources)"] == "actual"
    assert bases["Vertex AI Gemini + Search Grounding"] == "estimated"
    assert bases["BigQuery Query Scans (Pipeline + Huginn)"] == "estimated"
    assert "GCP Invoice Total (Cloud Run, Workflows, Storage)" not in bases
    assert len(out["costs"]["service_breakdown"]) == 3


def test_reusable_frontend_assets_and_lazy_cloud_logging_endpoint():
    from monitoring_service import _LOG_CACHE, _build_cloud_logging_filter, fetch_pipeline_logs

    f_clf, _, _ = _build_cloud_logging_filter(stage="execution", run_id="clf_123")
    assert 'NOT logName:"cloudaudit.googleapis.com"' in f_clf
    assert 'job_name="bim-industry-classifier"' in f_clf

    f_ing, _, _ = _build_cloud_logging_filter(stage="execution", run_id="run_123")
    assert 'NOT logName:"cloudaudit.googleapis.com"' in f_ing
    assert 'job_name="bim-weekly-ingestion"' in f_ing

    client = TestClient(dash_app.app)

    # New modular UI assets load cleanly and contain Airflow-inspired component primitives
    css_res = client.get("/static/monitor.css")
    assert css_res.status_code == 200
    assert "--pm-orange: var(--primary-orange, #FF5A00)" in css_res.text

    comp_res = client.get("/static/monitor_components.js")
    assert comp_res.status_code == 200
    assert "BIMMonitorComponents" in comp_res.text
    assert "renderPipelineGraph" in comp_res.text
    assert "renderRunGridMatrix" in comp_res.text
    assert "mountLogViewer" in comp_res.text

    html_res = client.get("/pipeline-monitor")
    assert html_res.status_code == 200
    assert "Run Grid" in html_res.text
    assert "Costs" in html_res.text
    assert "/static/monitor_components.js" in html_res.text

    # Test fetch_pipeline_logs sanitization with mocked Cloud Logging HTTP response
    _LOG_CACHE.clear()

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "entries": [
                    {
                        "timestamp": "2026-11-16T06:56:55Z",
                        "severity": "INFO",
                        "resource": {"labels": {"job_name": "bim-industry-classifier"}},
                        "textPayload": "Classifier Telemetry Summary ok; Bearer supersecretjwt123 token=secret_abc\nLine2",
                    }
                ]
            }

    class _FakeSession:
        def __init__(self, creds):
            self.creds = creds

        def post(self, url, json=None, timeout=10):
            return _FakeResp()

    with patch("google.auth.default", return_value=(object(), "asiaone-generative-ai")), patch(
        "google.auth.transport.requests.AuthorizedSession", _FakeSession
    ):
        logs_res = client.get("/api/monitor/logs?run_id=clf_test_1&stage=classifier&severity=ALL")
        assert logs_res.status_code == 200
        body = logs_res.json()
        assert body["available"] is True
        assert body["entry_count"] == 1
        assert "supersecretjwt123" not in body["entries"][0]["message"]
        assert "secret_abc" not in body["entries"][0]["message"]
        assert body["entries"][0]["stack_trace"] == "Line2"

    # When Cloud Logging credentials fail locally, returns graceful fallback with Console link (no 500 leak)
    _LOG_CACHE.clear()
    with patch("google.auth.default", side_effect=RuntimeError("No ADC")):
        out_fallback = fetch_pipeline_logs(run_id="r1", stage="trigger")
        assert out_fallback["available"] is False
        assert "console.cloud.google.com" in out_fallback["console_url"]


def test_review_routing_separation_classifier_stale_issues_and_structured_logs():
    from monitoring_service import _LOG_CACHE, _build_cloud_logging_filter, fetch_pipeline_logs

    now = datetime(2026, 11, 16, 10, 0, tzinfo=SGT)
    run = _make_run(
        "run_sep_1",
        now - timedelta(hours=2),
        clf_methods={"Tier 6: Error Fallback (No AI)": 2, "Tier 2: Safe Exact Match": 10},
        gemini_usage={"failed_calls": 2, "calls": 4},
    )

    res = compute_monitor_overview_from_data(
        raw_runs=[run],
        live_stats={
            "total_retained_records": 120,
            "dictionary_count": 1783,
            "latest_retained_published_at": datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc),  # > 9 days stale
            "pending_review_count": 42,
            "oldest_pending_review_sgt": "2026-11-01 00:00 SGT",
        },
        now_utc=now.astimezone(timezone.utc),
    )

    stages_by_id = {s["stage_id"]: s for s in res["stages"]}
    rr = stages_by_id["review_routing"]
    rr_metrics = rr["metrics"]
    assert rr_metrics["execution_status"] == "PASS"
    assert rr_metrics["live_backlog_warning"] is False
    assert rr_metrics["live_backlog_info"] is True
    assert rr_metrics["historical_routed"] == 2
    assert rr_metrics["live_pending_count"] == 42

    categories = {iss["category"] for iss in res["issues"]}
    assert "Classifier Quality" in categories
    assert "Stale Dashboard Data" in categories
    assert "Review Backlog" in categories

    # Structured jsonPayload + log_scope / scope_label formatting without AI
    flt_wf, res_wf, _ = _build_cloud_logging_filter(stage="trigger", run_id="run_123", workflow_execution_id="wf_abc")
    assert res_wf == "Cloud Workflows · bim-weekly-orchestration"
    assert 'labels.execution_id="wf_abc"' in flt_wf

    _LOG_CACHE.clear()

    class _StructuredResp:
        status_code = 200

        def json(self):
            return {
                "entries": [
                    {
                        "timestamp": "2026-11-16T07:00:00Z",
                        "severity": "WARNING",
                        "resource": {"labels": {"job_name": "bim-industry-classifier"}},
                        "jsonPayload": {
                            "event": "classifier_run_summary",
                            "processed": 12,
                            "fallback_errors": 2,
                            "api_key": "should_redact_xyz",
                        },
                    }
                ]
            }

    class _FakeSession2:
        def __init__(self, creds):
            pass

        def post(self, url, json=None, timeout=10):
            return _StructuredResp()

    with patch("google.auth.default", return_value=(object(), "asiaone-generative-ai")), patch(
        "google.auth.transport.requests.AuthorizedSession", _FakeSession2
    ):
        wf_logs = fetch_pipeline_logs(run_id="run_wf_1", stage="trigger", workflow_execution_id="wf_abc", severity="ALL")
        assert wf_logs["log_scope"] == "workflow"
        assert wf_logs["scope_label"] == "Workflow-level logs"

        logs = fetch_pipeline_logs(run_id="clf_struct_1", stage="classifier", severity="ALL")
        assert logs["available"] is True
        assert logs["log_scope"] == "task"
        assert logs["scope_label"] == "Task-specific logs"
        entry = logs["entries"][0]
        assert "classifier_run_summary" in entry["message"]
        assert "raw_payload" in entry
        assert "should_redact_xyz" not in entry["raw_payload"]
        assert "should_redact_xyz" not in entry["message"]


def test_default_weekly_selection_and_distinct_execution_types():
    now_utc = datetime(2026, 11, 17, 1, 0, tzinfo=timezone.utc)
    weekly_t = datetime(2026, 11, 16, 11, 21, tzinfo=SGT)
    hug_t = datetime(2026, 11, 17, 0, 32, tzinfo=SGT)
    clf_t = datetime(2026, 11, 17, 2, 0, tzinfo=SGT)

    weekly_run = _make_run("run_weekly_prod", weekly_t, exec_type="manual_backfill")
    hug_sources = {}
    for cfg in EXPECTED_SOURCES:
        pub = cfg["publisher"]
        if pub in ("Meta Ads", "Telegram"):
            # Simulate old buggy telemetry before fix where NOT_RUN became SUCCEEDED_ZERO with 0s
            hug_sources[pub] = {
                "publisher": pub,
                "source_type": cfg["source_type"],
                "status": "SUCCEEDED_ZERO",
                "raw_items": 0,
                "eligible_sponsored": 0,
                "new_records": 0,
                "updated_records": 0,
            }
        else:
            hug_sources[pub] = {
                "publisher": pub,
                "source_type": cfg["source_type"],
                "status": "NOT_RUN",
                "raw_items": 0,
                "eligible_sponsored": 0,
            }

    hug_run = {
        "pipeline_run_id": "huginn-backfill-20261116-163201-f61a82",
        "mode": "huginn_backfill",
        "status": "SUCCESS",
        "started_at": hug_t.astimezone(timezone.utc),
        "completed_at": (hug_t + timedelta(minutes=8)).astimezone(timezone.utc),
        "window_start": datetime(2026, 1, 1, 0, 0, tzinfo=SGT).astimezone(timezone.utc),
        "window_end": hug_t.astimezone(timezone.utc),
        "execution_type": "huginn_backfill_recovery",
        "telemetry_json": json.dumps(
            {
                "pipeline_run_id": "huginn-backfill-20261116-163201-f61a82",
                "sources": hug_sources,
                "ingestion": {"new_records": 26, "updated_records": 0, "total_eligible": 28},
                "huginn_discovery": {
                    "enabled": True,
                    "status": "SUCCESS",
                    "huginn_rows_scanned": 3183,
                    "already_in_bim": 203,
                    "screened_candidates": 412,
                    "absent_from_bim": 2980,
                    "confirmed_sponsored": 28,
                    "added": 26,
                    "social_links_matched": 62,
                    "social_attributed_records": 18,
                    "social_discovered_confirmed": 4,
                    "tier1_confirmed": 19,
                    "tier2_confirmed": 5,
                    "tier3_confirmed": 4,
                    "tier3_checked": 40,
                    "bq_bytes_billed": 50 * 1024 * 1024,
                    "bq_query_count": 3,
                },
            }
        ),
    }

    clf_only = {
        "pipeline_run_id": "clf_standalone_1",
        "mode": "classifier",
        "status": "SUCCESS",
        "started_at": clf_t.astimezone(timezone.utc),
        "completed_at": (clf_t + timedelta(minutes=1)).astimezone(timezone.utc),
        "execution_type": "manual_classifier",
        "telemetry_json": json.dumps({"pipeline_run_id": "clf_standalone_1", "classifier": {"processed": 26, "review_flagged": 3}}),
    }
    pre_run = _make_run("pre_1", weekly_t - timedelta(days=1), exec_type="preflight_only")
    dry_run = _make_run("dry_1", weekly_t - timedelta(days=2), exec_type="dry_run")
    rem_run = _make_run("rem_1", weekly_t - timedelta(days=3), exec_type="remediation")
    ver_run = _make_run("ver_1", weekly_t - timedelta(days=4), exec_type="verification")

    raw_runs = [clf_only, hug_run, weekly_run, pre_run, dry_run, rem_run, ver_run]
    ov = compute_monitor_overview_from_data(
        raw_runs=raw_runs,
        live_stats={"pending_review_count": 20, "total_retained_records": 986, "dictionary_count": 1783},
        now_utc=now_utc,
    )

    # Default weekly production run wins over newer classifier & Huginn backfill recovery
    assert ov["overview"]["selected_run_id"] == "run_weekly_prod"
    assert ov["overview"]["latest_run_id"] == "run_weekly_prod"
    assert ov["overview"]["latest_huginn_recovery_run"]["pipeline_run_id"] == "huginn-backfill-20261116-163201-f61a82"

    # Weekly run has huginn_discovery stage placed sequentially right after source_scrapers
    w_stages = {s["stage_id"]: s for s in ov["stages"]}
    assert list(ov["stages"][i]["stage_id"] for i in range(len(ov["stages"])))[:5] == [
        "trigger",
        "apify_preflight",
        "source_scrapers",
        "huginn_discovery",
        "bigquery_ingestion",
    ]
    assert w_stages["huginn_discovery"]["status"] == "SKIPPED"
    assert "Pre-Huginn" in w_stages["huginn_discovery"]["summary"]

    # Huginn recovery run normalizes all Apify sources to SKIPPED with None counts (not FAIL, not 0)
    hug_view = next(r for r in ov["runs"] if r["pipeline_run_id"] == "huginn-backfill-20261116-163201-f61a82")
    assert hug_view["execution_type"] == "huginn_backfill_recovery"
    for src in hug_view["sources"]:
        assert src["status"] == "SKIPPED"
        assert src["raw_items"] is None
        assert src["eligible_sponsored"] is None
    h_stage_map = {s["stage_id"]: s for s in hug_view["stages"]}
    assert h_stage_map["apify_preflight"]["status"] == "SKIPPED"
    assert h_stage_map["source_scrapers"]["status"] == "SKIPPED"
    assert h_stage_map["huginn_discovery"]["status"] == "PASS"
    cvm = hug_view["huginn_discovery"]["confirmed_vs_merged"]
    assert cvm["confirmed_sponsored"] == 28
    assert cvm["merged_to_bim"] == 26
    assert cvm["excluded_on_merge"] == 2
    assert "social_links_matched" in hug_view["huginn_discovery"]["url_connector_definitions"]

    # When specifically requesting Huginn recovery via run_id=, overview/stages switch without combining runs
    ov_hug_sel = compute_monitor_overview_from_data(
        raw_runs=raw_runs,
        live_stats={"pending_review_count": 20, "total_retained_records": 986, "dictionary_count": 1783},
        now_utc=now_utc,
        selected_run_id="huginn-backfill-20261116-163201-f61a82",
    )
    assert ov_hug_sel["overview"]["selected_run_id"] == "huginn-backfill-20261116-163201-f61a82"
    assert ov_hug_sel["overview"]["latest_run_id"] == "run_weekly_prod"
    assert ov_hug_sel["sources"][0]["status"] == "SKIPPED"
    assert ov_hug_sel["huginn_discovery"]["missed_content_rate"] is None or isinstance(
        ov_hug_sel["huginn_discovery"]["missed_content_rate"], dict
    )

    # Distinct labels preserved for remediation & verification & preflight & dry_run
    run_types = {r["pipeline_run_id"]: r["execution_type"] for r in ov["runs"]}
    assert run_types["rem_1"] == "remediation"
    assert run_types["ver_1"] == "verification"
    assert run_types["pre_1"] == "preflight_only"
    assert run_types["dry_1"] == "dry_run"


def test_source_status_semantics_and_huginn_degraded_stage():
    now_utc = datetime(2026, 11, 17, 1, 0, tzinfo=timezone.utc)
    run_t = datetime(2026, 11, 16, 0, 5, tzinfo=SGT)
    custom_sources = {}
    for cfg in EXPECTED_SOURCES:
        pub = cfg["publisher"]
        if pub == "AsiaOne":
            custom_sources[pub] = {"publisher": pub, "source_type": "website", "status": "SUCCEEDED", "raw_items": 10, "eligible_sponsored": 4}
        elif pub == "8days":
            custom_sources[pub] = {"publisher": pub, "source_type": "website", "status": "SUCCEEDED_ZERO", "raw_items": 3, "eligible_sponsored": 0}
        elif pub == "CNA":
            custom_sources[pub] = {"publisher": pub, "source_type": "website", "status": "FAILED", "raw_items": None, "eligible_sponsored": None, "error": "timeout"}
        elif pub == "Mothership":
            custom_sources[pub] = {"publisher": pub, "source_type": "website", "status": "NOT_RUN", "raw_items": 0, "eligible_sponsored": 0}
        elif pub == "Meta Ads":
            custom_sources[pub] = {"publisher": pub, "source_type": "social_paid", "status": "UNAVAILABLE", "raw_items": 0, "eligible_sponsored": 0}
        else:
            custom_sources[pub] = {"publisher": pub, "source_type": "website", "status": "SKIPPED", "raw_items": 0, "eligible_sponsored": 0}

    raw = [{
        "run_id": "run_sem_1",
        "mode": "weekly",
        "status": "PARTIAL_FAILURE",
        "started_at": run_t.astimezone(timezone.utc),
        "completed_at": (run_t + timedelta(minutes=3)).astimezone(timezone.utc),
        "window_start": (run_t - timedelta(days=7)).astimezone(timezone.utc),
        "window_end": run_t.astimezone(timezone.utc),
        "execution_type": "scheduled",
        "telemetry_json": json.dumps({
            "pipeline_run_id": "run_sem_1",
            "sources": custom_sources,
            "huginn_discovery": {"enabled": True, "status": "DEGRADED", "huginn_rows_scanned": 120, "confirmed_sponsored": 0, "error": "URL connector timeout"},
        }),
    }]
    ov = compute_monitor_overview_from_data(raw_runs=raw, live_stats={"pending_review_count": 5, "total_retained_records": 986, "dictionary_count": 1783}, now_utc=now_utc)
    src_map = {s["publisher"]: s for s in ov["sources"]}
    assert src_map["AsiaOne"]["status"] == "SUCCEEDED" and src_map["AsiaOne"]["eligible_sponsored"] == 4
    assert src_map["8days"]["status"] == "SUCCEEDED_ZERO" and src_map["8days"]["eligible_sponsored"] == 0
    assert src_map["CNA"]["status"] == "FAILED" and src_map["CNA"]["eligible_sponsored"] is None
    assert src_map["Mothership"]["status"] == "NOT_RUN" and src_map["Mothership"]["raw_items"] is None
    assert src_map["Meta Ads"]["status"] == "UNAVAILABLE" and src_map["Meta Ads"]["eligible_sponsored"] is None
    assert src_map["The Straits Times"]["status"] == "SKIPPED" and src_map["The Straits Times"]["raw_items"] is None

    stage_map = {s["stage_id"]: s for s in ov["stages"]}
    assert stage_map["huginn_discovery"]["status"] == "WARN"
    assert any(iss["stage_id"] == "huginn_discovery" for iss in ov["issues"])


def test_linked_content_endpoints_and_monitor_html_contract():
    client = TestClient(dash_app.app)

    fake_list = {
        "available": True,
        "total": 2,
        "page": 1,
        "limit": 6,
        "total_pages": 1,
        "items": [
            {
                "record_id": "web_sp_1",
                "publisher": "The Straits Times",
                "title": "Partner Spotlight Article",
                "content_url": "https://www.straitstimes.com/example-sponsored",
                "published_date": "2026-10-12",
                "origin": "Apify",
                "sponsors_raw": ["Brand A"],
                "is_huginn_recovery": False,
                "linked_post_count": 2,
                "sponsored_post_count": 1,
                "organic_post_count": 1,
                "linked_posts": [
                    {
                        "post_id": "p1",
                        "social_platform": "Facebook",
                        "profile": "straitstimes",
                        "post_url": "https://www.facebook.com/p1",
                        "post_time_sgt": "2026-10-12 10:00 SGT",
                        "caption_snippet": "[Sponsored] Presented by Brand A https://www.straitstimes.com/example-sponsored",
                        "is_explicit_sponsored": True,
                        "sponsorship_signal": "Explicit Sponsored Social",
                        "link_basis": "Canonical URL Match",
                    },
                    {
                        "post_id": "p2",
                        "social_platform": "Instagram",
                        "profile": "straitstimes",
                        "post_url": "https://www.instagram.com/p/p2",
                        "post_time_sgt": "2026-10-12 12:00 SGT",
                        "caption_snippet": "Read more in bio",
                        "is_explicit_sponsored": False,
                        "sponsorship_signal": "Organic / Editorial Social Share",
                        "link_basis": "Canonical URL Match",
                    },
                ],
            },
            {
                "record_id": "web_hug_2",
                "publisher": "AsiaOne",
                "title": "Editorial Post Share",
                "content_url": "https://www.asiaone.com/example-2",
                "published_date": "2026-09-01",
                "origin": "Huginn Recovery",
                "sponsors_raw": ["Brand B"],
                "is_huginn_recovery": True,
                "linked_post_count": 1,
                "sponsored_post_count": 0,
                "organic_post_count": 1,
                "linked_posts": [
                    {
                        "post_id": "p3",
                        "social_platform": "Facebook",
                        "profile": "asiaone",
                        "post_url": "https://www.facebook.com/p3",
                        "post_time_sgt": "2026-09-01 09:00 SGT",
                        "caption_snippet": "Check out this story",
                        "is_explicit_sponsored": False,
                        "sponsorship_signal": "Organic / Editorial Social Share",
                        "link_basis": "Canonical URL Match",
                    }
                ],
            },
        ],
    }

    fake_record_links = {
        "available": True,
        "found": True,
        "record": fake_list["items"][0],
        "huginn_articles": [{"article_id": "a1", "publisher": "The Straits Times", "url": "https://www.straitstimes.com/example-sponsored", "headline": "Partner Spotlight Article", "pipeline_source": "mastertable_articles", "published_date": "2026-10-12"}],
        "linked_posts": fake_list["items"][0]["linked_posts"],
    }

    with patch.object(dash_app.bq_service, "get_linked_content_list", return_value=fake_list), patch.object(
        dash_app.bq_service, "get_record_linked_content", return_value=fake_record_links
    ):
        r1 = client.get("/api/monitor/linked-content?page=1&limit=6&signal=all&origin=all")
        assert r1.status_code == 200
        assert "no-store" in r1.headers.get("cache-control", "")
        d1 = r1.json()
        assert d1["available"] is True
        assert d1["total"] == 2
        assert len(d1["items"]) == 2

        r2 = client.get("/api/content/web_sp_1/linked-content")
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["found"] is True
        assert len(d2["linked_posts"]) == 2
        assert d2["linked_posts"][0]["is_explicit_sponsored"] is True
        assert d2["linked_posts"][1]["is_explicit_sponsored"] is False

    with patch.object(
        dash_app.bq_service,
        "get_record_linked_content",
        return_value={"available": True, "found": False, "record": None, "huginn_articles": [], "linked_posts": []},
    ):
        r_missing = client.get("/api/content/does_not_exist/linked-content")
        assert r_missing.status_code == 200
        assert r_missing.json()["found"] is False

    with patch.object(
        dash_app.bq_service,
        "get_record_linked_content",
        return_value={"available": False, "found": True, "record": {"record_id": "x"}, "huginn_articles": [], "linked_posts": []},
    ):
        r_unavail = client.get("/api/content/x/linked-content")
        assert r_unavail.status_code == 200
        assert r_unavail.json()["available"] is False

    # Sidebar & Content Explorer HTML/JS attribution & simplification contracts
    pm_html = client.get("/pipeline-monitor").text
    assert 'id="pm-sidebar-huginn"' in pm_html
    assert 'id="pm-huginn-card"' not in pm_html
    assert 'id="pm-costs-assumptions"' in pm_html
    assert "GCP Invoice Total" not in pm_html

    ce_html = client.get("/content").text
    assert 'id="ce-linked-drawer"' in ce_html
    assert "Huginn URL Connector" not in ce_html

    ce_js = client.get("/static/content.js").text
    for forbidden in ("Huginn URL Connector", "Huginn Recovery", "Huginn Article", "Open Huginn URL"):
        assert forbidden not in ce_js

    pm_js = client.get("/static/pipeline_monitor.js").text
    assert 'selectedNode.kind === "stage" && selectedNode.id === "huginn_discovery"' in pm_js
    assert "Huginn was not enabled for this collection." in pm_js
    assert "Huginn Input" not in pm_js


def test_bq_cost_consolidation_avoids_huginn_double_count():
    from monitoring_service import compute_bq_cost_breakdown

    # When ingestion.bigquery already includes Huginn scan bytes (main.py accumulation),
    # compute_bq_cost_breakdown must NOT double-count huginn_tel["bq_bytes_billed"].
    one_tib = 1024**4
    no_dup = compute_bq_cost_breakdown(
        {"bytes_processed": one_tib, "bytes_billed": one_tib, "query_count": 5},
        {"bytes_processed": 0, "bytes_billed": 0, "query_count": 2},
        huginn_tel={"bq_bytes_processed": one_tib // 2, "bq_bytes_billed": one_tib // 2, "bq_query_count": 2},
    )
    assert no_dup["bytes_billed"] == one_tib
    assert no_dup["estimated_usd"] == 6.25

    # When ingestion.bigquery is absent (legacy recovery run), fallback uses huginn_tel once.
    fallback = compute_bq_cost_breakdown(
        None,
        None,
        huginn_tel={"bq_bytes_processed": one_tib, "bq_bytes_billed": one_tib, "bq_query_count": 2},
    )
    assert fallback["bytes_billed"] == one_tib
    assert fallback["estimated_usd"] == 6.25


def test_huginn_classifier_attribution_dropdown_and_healthy_review_backlog():
    now_utc = datetime(2026, 11, 17, 1, 0, tzinfo=timezone.utc)
    weekly_start = datetime(2026, 11, 16, 11, 21, tzinfo=SGT)
    hug_start = datetime(2026, 11, 17, 0, 32, tzinfo=SGT)
    clf_start = datetime(2026, 11, 17, 0, 35, tzinfo=SGT)  # 3m after Huginn

    weekly_run = _make_run("run_20261116_032125_96888c16", weekly_start, exec_type="manual_backfill")
    hug_run = {
        "pipeline_run_id": "huginn-backfill-20261116-163201-f61a82",
        "mode": "huginn_backfill",
        "status": "SUCCESS",
        "started_at": hug_start.astimezone(timezone.utc),
        "completed_at": (hug_start + timedelta(minutes=2)).astimezone(timezone.utc),
        "window_start": datetime(2026, 1, 1, 0, 0, tzinfo=SGT).astimezone(timezone.utc),
        "window_end": hug_start.astimezone(timezone.utc),
        "execution_type": "huginn_backfill_recovery",
        "telemetry_json": json.dumps(
            {
                "pipeline_run_id": "huginn-backfill-20261116-163201-f61a82",
                "sources": {},
                "ingestion": {"new_records": 26, "updated_records": 0},
                "huginn_discovery": {"enabled": True, "status": "SUCCESS", "huginn_rows_scanned": 14201, "confirmed_sponsored": 28, "added": 26},
            }
        ),
    }
    clf_hug = {
        "pipeline_run_id": "clf_35b2d9f82dc2",
        "mode": "classifier_only",
        "status": "SUCCESS",
        "started_at": clf_start.astimezone(timezone.utc),
        "completed_at": (clf_start + timedelta(minutes=1)).astimezone(timezone.utc),
        "execution_type": "manual_classifier",
        "telemetry_json": json.dumps(
            {
                "classifier": {
                    "engine": "BIMV22Matcher",
                    "status": "completed",
                    "records": {"processed": 26, "output_rows": 27, "no_review": 18, "review_flagged": 9, "routed_to_dashboard_review": 9},
                    "gemini_usage": {"gemini_calls": 9, "failed_calls": 0, "input_tokens": 2000, "output_tokens": 500},
                }
            }
        ),
    }

    live_stats = {
        "pending_review_count": 90,
        "total_retained_records": 986,
        "dictionary_count": 1783,
        "latest_retained_published_at": now_utc - timedelta(days=2),
    }

    # 1. Default view selects weekly run (NOT Huginn's classifier!) and stays Healthy even with 90 awaiting approvals
    ov_weekly = compute_monitor_overview_from_data(raw_runs=[clf_hug, hug_run, weekly_run], live_stats=live_stats, now_utc=now_utc)
    assert ov_weekly["overview"]["selected_run_id"] == "run_20261116_032125_96888c16"
    assert ov_weekly["classifier"]["available"] is False
    assert ov_weekly["overview"]["overall_health"] == "Healthy"
    assert ov_weekly["overview"]["actionable_issue_count"] == 0
    rb_issue = next(i for i in ov_weekly["issues"] if i["category"] == "Review Backlog")
    assert rb_issue["severity"] == "info" and rb_issue["actionable"] is False

    # Dropdown labels & selector visibility exclude clf_* standalone rows while formatting weekly/Huginn cleanly
    by_rid = {r["pipeline_run_id"]: r for r in ov_weekly["runs"]}
    assert by_rid["run_20261116_032125_96888c16"]["show_in_selector"] is True
    assert "9–15 Nov 2026 · Weekly Collection · Recovered" == by_rid["run_20261116_032125_96888c16"]["dropdown_label"]
    assert by_rid["huginn-backfill-20261116-163201-f61a82"]["show_in_selector"] is True
    assert "Historical Huginn Recovery · Success" == by_rid["huginn-backfill-20261116-163201-f61a82"]["dropdown_label"]
    assert by_rid["clf_35b2d9f82dc2"]["show_in_selector"] is False

    # 2. Selecting Huginn recovery cleanly attaches clf_35b2d9f82dc2 both in Graph & Run Grid
    ov_hug = compute_monitor_overview_from_data(
        raw_runs=[clf_hug, hug_run, weekly_run],
        live_stats=live_stats,
        now_utc=now_utc,
        selected_run_id="huginn-backfill-20261116-163201-f61a82",
    )
    assert ov_hug["classifier"]["available"] is True
    assert ov_hug["classifier"]["source_run_id"] == "clf_35b2d9f82dc2"
    hug_stages = {s["stage_id"]: s for s in ov_hug["stages"]}
    assert hug_stages["huginn_discovery"]["summary"] == "26 recovered"
    assert hug_stages["classifier"]["status"] == "PASS"
    assert hug_stages["classifier"]["summary"] == "26 processed"
    assert hug_stages["review_routing"]["status"] == "PASS"
    assert hug_stages["review_routing"]["summary"] == "9 routed"

    hug_grid_stages = {s["stage_id"]: s for s in by_rid["huginn-backfill-20261116-163201-f61a82"]["stages"]}
    assert hug_grid_stages["classifier"]["status"] == "PASS"
    assert hug_grid_stages["review_routing"]["status"] == "PASS"

    # 3. Verify frontend sidebar sections default collapsed and Missed Content uses compact 3-column table
    pm_js = (DASH_ROOT / "static" / "pipeline_monitor.js").read_text(encoding="utf-8")
    assert '<details class="pm-sb-details" open>' not in pm_js
    assert '<table class="pm-missed-table">' in pm_js




