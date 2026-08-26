import os
import time
import json
import hashlib
import asyncio
from typing import Dict, Any, Optional
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from bigquery_client import BigQueryDataService

BUILD_VERSION = "2.14.9"
BUILD_TIMESTAMP = "2026-08-25T12:15:00+08:00"

app = FastAPI(title="BIM Business Intelligence Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bq_service = BigQueryDataService()

@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    # Always prevent stale caching of HTML pages, API responses, and static files
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


# No unsafe in-memory caching: all requests read directly from BigQuery physical serving tables,
# ensuring 100% multi-instance consistency across all Cloud Run instances.

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/api/version")
async def get_version():
    freshness = await asyncio.to_thread(bq_service.get_freshness_status)
    return {
        "revision": os.environ.get("K_REVISION", "bim-dashboard-local"),
        "build_version": BUILD_VERSION,
        "build_timestamp": BUILD_TIMESTAMP,
        **freshness
    }

@app.get("/api/health")
async def get_health():
    freshness = await asyncio.to_thread(bq_service.get_freshness_status)
    return {
        "status": "healthy",
        "service": "bim-dashboard",
        **freshness
    }

@app.get("/", response_class=FileResponse)
@app.get("/dashboard", response_class=FileResponse)
async def serve_index():
    return FileResponse("static/index.html")

@app.get("/review", response_class=FileResponse)
async def serve_review():
    return FileResponse("static/review.html")

@app.get("/content", response_class=FileResponse)
async def serve_content():
    return FileResponse("static/content.html")

@app.get("/api/review/summary")
async def get_review_summary():
    try:
        return await asyncio.to_thread(bq_service.get_review_summary)
    except Exception as e:
        print(f"Error in /api/review/summary: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/review/charts")
async def get_review_charts():
    try:
        return await asyncio.to_thread(bq_service.get_review_charts)
    except Exception as e:
        print(f"Error in /api/review/charts: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/review/queue", methods=["GET", "POST"])
async def get_review_queue(
    payload: Optional[Dict[str, Any]] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    search: Optional[str] = None,
    review_flag: Optional[str] = None,
    industry: Optional[str] = None,
    status: Optional[str] = None
):
    payload = payload or {}
    q_page = page or payload.get("page", 1)
    q_limit = limit or payload.get("limit", 10)
    q_search = search if search is not None else payload.get("search", "")
    q_review_flag = review_flag or payload.get("review_flag", "All")
    q_industry = industry or payload.get("industry", "All")
    q_status = status or payload.get("status", "Outstanding")
    try:
        return await asyncio.to_thread(
            bq_service.get_review_queue,
            page=q_page,
            limit=q_limit,
            search=q_search,
            review_flag=q_review_flag,
            industry=q_industry,
            status=q_status
        )
    except Exception as e:
        print(f"Error in /api/review/queue: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/review/sponsors/search")
async def search_sponsors(q: str = ""):
    try:
        return await asyncio.to_thread(bq_service.search_sponsors, q)
    except Exception as e:
        print(f"Error in /api/review/sponsors/search: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/sponsors/check-duplicate")
async def check_duplicate_sponsors(payload: Dict[str, Any]):
    name = payload.get("normalized_name", "")
    try:
        return await asyncio.to_thread(bq_service.check_duplicate_sponsors, name)
    except Exception as e:
        print(f"Error in /api/review/sponsors/check-duplicate: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/sponsors/create")
async def create_new_sponsor(payload: Dict[str, Any]):
    print(f"[API_CREATE_SPONSOR] Received payload: {payload}")
    name = payload.get("normalized_name") or payload.get("true_name")
    industry = payload.get("industry") or payload.get("primary_industry")
    aliases = payload.get("aliases")
    alias = payload.get("alias")
    if not name or not industry:
        raise HTTPException(status_code=400, detail="normalized_name and industry are required.")
    try:
        res = await asyncio.to_thread(
            bq_service.create_new_sponsor,
            normalized_name=name,
            industry=industry,
            aliases=aliases,
            alias=alias
        )
        print(f"[API_CREATE_SPONSOR] Success response: {res}")
        bq_service.bump_data_version()
        return res
    except Exception as e:
        print(f"Error in /api/review/sponsors/create: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/delete-record")
async def delete_review_record(payload: Dict[str, Any]):
    record_id = payload.get("record_id")
    reason = payload.get("reason")
    notes = payload.get("notes")
    reviewer = payload.get("reviewer", "Sponsor Reviewer")
    if not record_id or not reason:
        raise HTTPException(status_code=400, detail="record_id and reason are required.")
    try:
        res = await asyncio.to_thread(
            bq_service.delete_review_record,
            record_id=record_id,
            reason=reason,
            notes=notes,
            reviewer=reviewer
        )
        return res
    except Exception as e:
        print(f"Error in /api/review/delete-record: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/save-resolution")
async def save_resolved_sponsors(payload: Dict[str, Any], background_tasks: BackgroundTasks):
    t0 = time.perf_counter()
    timings = {"T0_received": t0}

    record_id = payload.get("record_id")
    sponsors_list = payload.get("sponsors_list") or payload.get("sponsors") or []

    # Support top-level normalized_sponsor & aliases
    if not sponsors_list and payload.get("normalized_sponsor"):
        sponsors_list = [{
            "sponsor_name": payload.get("normalized_sponsor"),
            "industry": payload.get("final_industry") or payload.get("industry") or "Unclassified",
            "aliases": payload.get("aliases") or [],
            "alias": payload.get("alias"),
            "is_new": payload.get("create_new_sponsor", False)
        }]
    elif sponsors_list and len(sponsors_list) == 1 and payload.get("aliases") and not sponsors_list[0].get("aliases"):
        sponsors_list[0]["aliases"] = payload.get("aliases")

    if not record_id or not sponsors_list:
        raise HTTPException(status_code=400, detail="record_id and sponsors_list (or normalized_sponsor) are required.")

    t1 = time.perf_counter()
    timings["T1_payload_validated"] = t1

    print(f"[API_SAVE_RESOLUTION] record_id={record_id}, normalized_sponsor={payload.get('normalized_sponsor') or sponsors_list[0].get('sponsor_name')}, aliases={payload.get('aliases') or sponsors_list[0].get('aliases')}, sponsors_list={sponsors_list}")

    try:
        res = await asyncio.to_thread(
            bq_service.save_resolved_sponsors_review,
            record_id=record_id,
            sponsors_list=sponsors_list,
            add_alias=payload.get("add_alias", False) or bool(payload.get("aliases")),
            raw_text=payload.get("raw_text"),
            notes=payload.get("notes"),
            reviewer=payload.get("reviewer", "Sponsor Reviewer"),
            timing_collector=timings
        )

        t6 = timings.get("T6_serving_synced", time.perf_counter())

        # Schedule non-blocking background refresh of daily analysis and package windows
        background_tasks.add_task(bq_service.sync_downstream_aggregates, record_id)
        t7 = time.perf_counter()
        timings["T7_aggregates_scheduled"] = t7

        t8 = time.perf_counter()
        timings["T8_response_constructed"] = t8

        t9 = time.perf_counter()
        timings["T9_response_returned"] = t9

        elapsed_dict = {
            "t0_t1_payload_ms": round((t1 - t0) * 1000, 2),
            "t1_t2_dictionary_ms": round((timings.get("T2_dict_completed", t1) - t1) * 1000, 2),
            "t2_t6_atomic_commit_ms": round((t6 - timings.get("T2_dict_completed", t1)) * 1000, 2),
            "t6_t7_async_schedule_ms": round((t7 - t6) * 1000, 2),
            "t7_t9_response_ms": round((t9 - t7) * 1000, 2),
            "total_backend_ms": round((t9 - t0) * 1000, 2)
        }
        res["timings"] = elapsed_dict

        print(f"[SAVE_TIMINGS] record_id={record_id} total_ms={elapsed_dict['total_backend_ms']} "
              f"dict_ms={elapsed_dict['t1_t2_dictionary_ms']} commit_ms={elapsed_dict['t2_t6_atomic_commit_ms']} "
              f"status=SUCCESS")

        res["sync_status"] = "success"
        res["message"] = "Review saved and dashboard serving tables synced successfully."
        return res
    except Exception as e:
        print(f"Error in /api/review/save-resolution for record {record_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/action")
async def apply_review_action(payload: Dict[str, Any]):
    record_id = payload.get("record_id")
    action = payload.get("action")
    if not record_id or not action:
        raise HTTPException(status_code=400, detail="record_id and action are required.")
    try:
        old_state = await asyncio.to_thread(bq_service.get_record_state, record_id)

        res = await asyncio.to_thread(
            bq_service.apply_human_review_action,
            record_id=record_id,
            action=action,
            correct_sponsor=payload.get("correct_sponsor"),
            correct_industry=payload.get("correct_industry"),
            aliases=payload.get("aliases"),
            parent_sponsor_id=payload.get("parent_sponsor_id"),
            notes=payload.get("notes"),
            reviewer=payload.get("reviewer", "Sponsor Reviewer")
        )

        new_state = await asyncio.to_thread(bq_service.get_record_state, record_id)

        sync_ok = await asyncio.to_thread(
            bq_service.sync_record_to_dashboard_content,
            record_id,
            old_state,
            new_state
        )

        if sync_ok:
            res["sync_status"] = "success"
            res["message"] = "Review saved and dashboard serving tables synced successfully."
        else:
            res["sync_status"] = "pending"
            res["message"] = "Review saved, dashboard sync pending."
        return res
    except Exception as e:
        print(f"Error in /api/review/action: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/filters")
async def get_filters():
    try:
        return await asyncio.to_thread(bq_service.get_filter_options)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def sanitize_filters(filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not isinstance(filters, dict):
        filters = {}
    f = dict(filters)
    if not f.get("start_date") or not f.get("end_date"):
        f["start_date"] = "2026-07-27"
        f["end_date"] = "2026-08-23"
    if not f.get("publisher"):
        f["publisher"] = "All"
    if not f.get("final_industry"):
        f["final_industry"] = "All"
    if not f.get("platform"):
        f["platform"] = "All"
    if not f.get("display_format"):
        f["display_format"] = "All"
    return f

@app.post("/api/dashboard/summary")
async def get_summary(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_kpi_summary, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/summary: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/weekly-trend")
async def get_weekly_trend(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_weekly_trend, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/weekly-trend: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/publishers")
async def get_publishers(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    selected_pub = filters.get("selected_publisher") or "The Straits Times"
    try:
        return await asyncio.to_thread(bq_service.get_publisher_analysis, filters, selected_pub)
    except Exception as e:
        print(f"Error in /api/dashboard/publishers: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/industries")
async def get_industries(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    selected_ind = filters.get("selected_industry") or "BFI (Banking, Finance & Insurance)"
    try:
        return await asyncio.to_thread(bq_service.get_industry_analysis, filters, selected_ind)
    except Exception as e:
        print(f"Error in /api/dashboard/industries: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/company-spotlight")
async def get_company_spotlight(payload: Optional[Dict[str, Any]] = None):
    payload = payload or {}
    filters = sanitize_filters(payload.get("filters"))
    company_name = payload.get("company_name", "DBS")
    source_context = payload.get("source_context", "")
    try:
        return await asyncio.to_thread(bq_service.get_company_spotlight, filters, company_name, source_context)
    except Exception as e:
        print(f"Error in /api/dashboard/company-spotlight: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/cross-market")
async def get_cross_market(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_cross_market, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/cross-market: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/competitors")
async def get_competitors(filters: Optional[Dict[str, Any]] = None):
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_competitor_signals, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/competitors: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/dashboard/content")
async def get_content(payload: Optional[Dict[str, Any]] = None):
    payload = payload or {}
    filters = sanitize_filters(payload.get("filters"))
    page = payload.get("page", 1)
    limit = payload.get("limit", 50)
    try:
        return await asyncio.to_thread(bq_service.get_content_explorer, filters, page, limit)
    except Exception as e:
        print(f"Error in /api/dashboard/content: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
