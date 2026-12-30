import os
import time
import asyncio
from typing import Dict, Any, Optional
from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
try:
    from dashboard.queries import BigQueryDataService, fetch_monitor_overview, fetch_pipeline_logs
except ImportError:
    from queries import BigQueryDataService, fetch_monitor_overview, fetch_pipeline_logs

BUILD_VERSION = "2.31.0"
BUILD_TIMESTAMP = "2026-11-18T18:00:00+08:00"

app = FastAPI(title="BIM Business Intelligence Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bq_service = BigQueryDataService()

@app.on_event("startup")
async def startup_warmup():
    asyncio.create_task(asyncio.to_thread(bq_service.get_dictionary_entries))

@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    # Force browsers and reverse proxies not to cache stale data across deployments
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# No unsafe in-memory caching: all requests read directly from BigQuery physical serving tables,
# ensuring 100% multi-instance consistency across all Cloud Run instances.

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon():
    return FileResponse(os.path.join(STATIC_DIR, "favicon.ico"), media_type="image/x-icon")


@app.get("/favicon.svg", include_in_schema=False)
async def serve_favicon_svg():
    return FileResponse(os.path.join(STATIC_DIR, "favicon.svg"), media_type="image/svg+xml")


@app.get("/apple-touch-icon.png", include_in_schema=False)
async def serve_apple_touch_icon():
    return FileResponse(os.path.join(STATIC_DIR, "apple-touch-icon.png"), media_type="image/png")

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
@app.get("/overview", response_class=FileResponse)
async def serve_index():
    return FileResponse(os.path.join(TEMPLATES_DIR, "index.html"))

@app.get("/advertisers")
async def serve_advertisers():
    return RedirectResponse(url="/", status_code=302)

@app.get("/publishers")
async def serve_publishers():
    return RedirectResponse(url="/", status_code=302)

@app.get("/campaigns")
async def serve_campaigns():
    return RedirectResponse(url="/", status_code=302)

@app.get("/review", response_class=FileResponse)
async def serve_review():
    return FileResponse(os.path.join(TEMPLATES_DIR, "review.html"))

@app.get("/content")
async def serve_content():
    return RedirectResponse(url="/", status_code=302)

@app.get("/dictionary")
async def serve_dictionary():
    return RedirectResponse(url="/review?tab=dictionary", status_code=302)

@app.get("/api/campaigns")
async def get_campaigns(search: str = "", industry: str = "All", publisher: str = "All"):
    try:
        return await asyncio.to_thread(bq_service.get_campaigns_list, search, industry, publisher)
    except Exception as e:
        print(f"Error in /api/campaigns: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/campaigns/{campaign_id}")
async def get_campaign_detail(campaign_id: str):
    try:
        return await asyncio.to_thread(bq_service.get_campaign_detail, campaign_id)
    except Exception as e:
        print(f"Error in /api/campaigns/{campaign_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/advertisers")
async def get_advertisers(
    search: str = "",
    industry: str = "All",
    publisher: str = "All",
    limit: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
):
    try:
        return await asyncio.to_thread(bq_service.get_advertisers_list, search, industry, publisher, limit, start_date, end_date)
    except Exception as e:
        print(f"Error in /api/advertisers: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/advertisers/{sponsor:path}/campaigns")
async def get_advertiser_campaigns(sponsor: str):
    try:
        return await asyncio.to_thread(bq_service.get_advertiser_campaigns, sponsor)
    except Exception as e:
        print(f"Error in /api/advertisers/{sponsor}/campaigns: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/publishers")
async def get_publishers_summary():
    try:
        return await asyncio.to_thread(bq_service.get_publishers_summary)
    except Exception as e:
        print(f"Error in /api/publishers: {e}")
        raise HTTPException(status_code=500, detail=str(e))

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

@app.get("/api/dashboard/brand-search")
async def dashboard_brand_search(q: str = ""):
    try:
        return await asyncio.to_thread(bq_service.search_sponsors, q)
    except Exception as e:
        print(f"Error in /api/dashboard/brand-search: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/sponsors/check-duplicate")
async def check_duplicate_sponsors(payload: Dict[str, Any]):
    name = payload.get("normalized_name", "")
    try:
        return await asyncio.to_thread(bq_service.check_duplicate_sponsors, name)
    except Exception as e:
        print(f"Error in /api/review/sponsors/check-duplicate: {e}")
        raise HTTPException(status_code=500, detail=str(e))

def _parse_optional_bool(val: Any) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "yes", "1"):
            return True
        if s in ("false", "no", "0"):
            return False
    return None

@app.post("/api/review/sponsors/create")
async def create_new_sponsor(payload: Dict[str, Any]):
    print(f"[API_CREATE_SPONSOR] Received payload: {payload}")
    name = payload.get("normalized_name") or payload.get("true_name") or payload.get("canonical_name")
    industry = payload.get("industry") or payload.get("primary_industry")
    aliases = payload.get("aliases")
    alias = payload.get("alias")
    is_event = _parse_optional_bool(payload.get("is_event"))
    confirm_distinct = bool(payload.get("confirm_distinct", False))
    confirm_is_event = bool(payload.get("confirm_is_event", False))
    parent_sponsor_id = payload.get("parent_sponsor_id") or payload.get("subsumed_under_id")
    clear_parent = bool(payload.get("clear_parent", False))
    entity_type = payload.get("entity_type")
    legal_name = payload.get("legal_name")
    sub_industry = payload.get("sub_industry")
    verification_status = payload.get("verification_status")
    supporting_evidence = payload.get("supporting_evidence")
    parent_ids = payload.get("parent_ids")
    parents = payload.get("parents")
    run_auto_resolve = bool(payload.get("run_auto_resolve", False))
    if not name or not industry:
        raise HTTPException(status_code=400, detail="normalized_name and industry are required.")
    try:
        res = await asyncio.to_thread(
            bq_service.create_new_sponsor,
            normalized_name=name,
            industry=industry,
            aliases=aliases,
            alias=alias,
            is_event=is_event,
            confirm_distinct=confirm_distinct,
            confirm_is_event=confirm_is_event,
            parent_sponsor_id=parent_sponsor_id,
            clear_parent=clear_parent,
            entity_type=entity_type,
            legal_name=legal_name,
            sub_industry=sub_industry,
            verification_status=verification_status,
            supporting_evidence=supporting_evidence,
            parent_ids=parent_ids,
            parents=parents,
            run_auto_resolve=run_auto_resolve,
        )
        print(f"[API_CREATE_SPONSOR] Success response: {res}")
        bq_service.bump_data_version()
        return res
    except ValueError as ve:
        msg = str(ve)
        if getattr(ve, "duplicates", None):
            return JSONResponse(status_code=409, content={"detail": msg, "duplicates": ve.duplicates, "requires_confirmation": True})
        raise HTTPException(status_code=400, detail=msg)
    except Exception as e:
        print(f"Error in /api/review/sponsors/create: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/delete-record")
async def delete_review_record(payload: Dict[str, Any]):
    record_id = payload.get("record_id")
    reason = payload.get("reason")
    reviewer = payload.get("reviewer", "Sponsor Reviewer")
    if not record_id or not reason:
        raise HTTPException(status_code=400, detail="record_id and reason are required.")
    try:
        res = await asyncio.to_thread(
            bq_service.delete_review_record,
            record_id=record_id,
            reason=reason,
            reviewer=reviewer
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        print(f"Error in /api/review/delete-record: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/review/save-resolution")
async def save_resolved_sponsors(payload: Dict[str, Any]):
    t0 = time.perf_counter()
    timings = {"T0_received": t0}

    record_id = payload.get("record_id")
    review_item_key = payload.get("review_item_key")
    target_sponsor_name = payload.get("target_sponsor_name")
    items_payload = payload.get("items") or []
    raw_record_ids = payload.get("record_ids") or []
    if isinstance(raw_record_ids, str):
        raw_record_ids = [raw_record_ids]
    target_record_ids = list(dict.fromkeys([
        str(rid).strip() for rid in ([record_id] + list(raw_record_ids) + [it.get("record_id") for it in items_payload if isinstance(it, dict)]) if rid and str(rid).strip()
    ]))
    if not record_id and target_record_ids:
        record_id = target_record_ids[0]
    sponsors_list = payload.get("sponsors_list") or payload.get("sponsors") or []

    # Support top-level normalized_sponsor & aliases
    if not sponsors_list and payload.get("normalized_sponsor"):
        sponsors_list = [{
            "sponsor_name": payload.get("normalized_sponsor"),
            "industry": payload.get("final_industry") or payload.get("industry") or "Unclassified",
            "aliases": payload.get("aliases") or [],
            "alias": payload.get("alias"),
            "is_event": _parse_optional_bool(payload.get("is_event")),
            "is_new": payload.get("create_new_sponsor", False),
            "confirm_distinct": bool(payload.get("confirm_distinct", False)),
            "confirm_is_event": bool(payload.get("confirm_is_event", False)),
            "parent_sponsor_id": payload.get("parent_sponsor_id") or payload.get("subsumed_under_id"),
            "clear_parent": bool(payload.get("clear_parent", False)),
        }]
    elif sponsors_list and len(sponsors_list) == 1 and payload.get("aliases") and not sponsors_list[0].get("aliases"):
        sponsors_list[0]["aliases"] = payload.get("aliases")

    if not target_record_ids or not sponsors_list:
        raise HTTPException(status_code=400, detail="record_id (or record_ids/items) and sponsors_list (or normalized_sponsor) are required.")

    t1 = time.perf_counter()
    timings["T1_payload_validated"] = t1

    print(f"[API_SAVE_RESOLUTION] record_ids={target_record_ids}, review_item_key={review_item_key}, items={len(items_payload)}, normalized_sponsor={payload.get('normalized_sponsor') or sponsors_list[0].get('sponsor_name')}")

    try:
        if len(items_payload) > 0 or len(target_record_ids) > 1:
            res = await asyncio.to_thread(
                bq_service.save_grouped_sponsors_review,
                record_ids=target_record_ids,
                sponsors_list=sponsors_list,
                add_alias=payload.get("add_alias", False) or bool(payload.get("aliases")),
                raw_text=payload.get("raw_text"),
                reviewer=payload.get("reviewer", "Sponsor Reviewer"),
                timing_collector=timings,
                items=items_payload or None,
            )
        else:
            res = await asyncio.to_thread(
                bq_service.save_resolved_sponsors_review,
                record_id=target_record_ids[0],
                sponsors_list=sponsors_list,
                add_alias=payload.get("add_alias", False) or bool(payload.get("aliases")),
                raw_text=payload.get("raw_text"),
                reviewer=payload.get("reviewer", "Sponsor Reviewer"),
                timing_collector=timings,
                review_item_key=review_item_key,
                target_sponsor_name=target_sponsor_name,
            )

        t6 = timings.get("T6_serving_synced", time.perf_counter())
        t8 = time.perf_counter()
        timings["T8_response_constructed"] = t8
        t9 = time.perf_counter()
        timings["T9_response_returned"] = t9

        elapsed_dict = {
            "t0_t1_payload_ms": round((t1 - t0) * 1000, 2),
            "t1_t2_dictionary_ms": round((timings.get("T2_dict_completed", t1) - t1) * 1000, 2),
            "t2_t6_atomic_commit_ms": round((t6 - timings.get("T2_dict_completed", t1)) * 1000, 2),
            "t7_t9_response_ms": round((t9 - t6) * 1000, 2),
            "total_backend_ms": round((t9 - t0) * 1000, 2)
        }
        res["timings"] = elapsed_dict

        print(f"[SAVE_TIMINGS] record_id={record_id} total_ms={elapsed_dict['total_backend_ms']} "
              f"dict_ms={elapsed_dict['t1_t2_dictionary_ms']} commit_ms={elapsed_dict['t2_t6_atomic_commit_ms']} "
              f"status=SUCCESS")

        res["sync_status"] = "success"
        res["message"] = "Review saved successfully."

        # Trigger campaign reclustering asynchronously in background
        try:
            from pipeline.classifier.campaigns import run_campaign_clustering
            asyncio.create_task(asyncio.to_thread(run_campaign_clustering, save=True, lookback_days=30))
        except Exception as ce:
            print(f"[CAMPAIGN_RECLUSTER_WARN] {ce}")

        return res
    except ValueError as ve:
        msg = str(ve)
        if getattr(ve, "duplicates", None):
            return JSONResponse(status_code=409, content={"detail": msg, "duplicates": ve.duplicates, "requires_confirmation": True})
        raise HTTPException(status_code=400, detail=msg)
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
        res = await asyncio.to_thread(
            bq_service.apply_human_review_action,
            record_id=record_id,
            action=action,
            correct_sponsor=payload.get("correct_sponsor"),
            correct_industry=payload.get("correct_industry"),
            aliases=payload.get("aliases"),
            parent_sponsor_id=payload.get("parent_sponsor_id"),
            reviewer=payload.get("reviewer", "Sponsor Reviewer")
        )
        bq_service.bump_data_version()
        res["sync_status"] = "success"
        res["message"] = "Review saved successfully."

        # Trigger campaign reclustering asynchronously in background
        try:
            from pipeline.classifier.campaigns import run_campaign_clustering
            asyncio.create_task(asyncio.to_thread(run_campaign_clustering, save=True, lookback_days=30))
        except Exception as ce:
            print(f"[CAMPAIGN_RECLUSTER_WARN] {ce}")

        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        print(f"Error in /api/review/action: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/filters")
async def get_filters():
    try:
        return await asyncio.to_thread(bq_service.get_filter_options)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def sanitize_filters(filters: Optional[Dict[str, Any]] = None, default_dates: bool = False) -> Dict[str, Any]:
    if not isinstance(filters, dict):
        filters = {}
    f = dict(filters)
    # Never force hardcoded August 2026 dates; if dates are omitted, let queries return full unconstrained dataset
    if not f.get("publisher"):
        f["publisher"] = "All"
    if not f.get("final_industry"):
        f["final_industry"] = "All"
    if not f.get("platform"):
        f["platform"] = "All"
    if not f.get("display_format"):
        f["display_format"] = "All"
    sv_raw = str(f.get("sponsor_view") or "individual").strip().lower()
    f["sponsor_view"] = "parent_groups" if sv_raw in ("parent_groups", "parent", "groups") else "individual"
    return f

async def _extract_request_data(request: Request) -> Dict[str, Any]:
    if request.method == "POST":
        try:
            body = await request.json()
            return body if isinstance(body, dict) else {}
        except Exception:
            return {}
    return dict(request.query_params)

def _extract_filters_from_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    if "filters" in payload and isinstance(payload["filters"], dict):
        return payload["filters"]
    return payload

@app.api_route("/api/dashboard/summary", methods=["GET", "POST"])
async def get_summary(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    try:
        return await asyncio.to_thread(bq_service.get_kpi_summary, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/summary: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/weekly-trend", methods=["GET", "POST"])
async def get_weekly_trend(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    try:
        return await asyncio.to_thread(bq_service.get_weekly_trend, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/weekly-trend: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/publishers", methods=["GET", "POST"])
async def get_publishers(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    selected_pub = filters.get("selected_publisher") or data.get("selected_publisher") or "AsiaOne"
    try:
        return await asyncio.to_thread(bq_service.get_publisher_analysis, filters, selected_pub)
    except Exception as e:
        print(f"Error in /api/dashboard/publishers: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/industries", methods=["GET", "POST"])
async def get_industries(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    selected_ind = filters.get("selected_industry") or data.get("selected_industry") or "Financial Services (Banking, Insurance, FinTech)"
    try:
        return await asyncio.to_thread(bq_service.get_industry_analysis, filters, selected_ind)
    except Exception as e:
        print(f"Error in /api/dashboard/industries: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/company-spotlight", methods=["GET", "POST"])
async def get_company_spotlight(request: Request):
    payload = await _extract_request_data(request)
    raw_filters = payload.get("filters") if "filters" in payload else payload
    has_explicit_dates = bool(isinstance(raw_filters, dict) and (raw_filters.get("start_date") or raw_filters.get("end_date")))
    filters = sanitize_filters(raw_filters, default_dates=has_explicit_dates)
    company_name = payload.get("company_name", "DBS")
    source_context = payload.get("source_context", "")
    sponsor_id = payload.get("sponsor_id")
    try:
        return await asyncio.to_thread(bq_service.get_company_spotlight, filters, company_name, source_context, sponsor_id)
    except Exception as e:
        print(f"Error in /api/dashboard/company-spotlight: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/telegram-engagement", methods=["GET", "POST"])
async def get_telegram_engagement(request: Request):
    data = await _extract_request_data(request)
    raw_filters = _extract_filters_from_payload(data)
    has_explicit_dates = bool(isinstance(raw_filters, dict) and (raw_filters.get("start_date") or raw_filters.get("end_date")))
    filters = sanitize_filters(raw_filters, default_dates=has_explicit_dates)
    try:
        return await asyncio.to_thread(bq_service.get_telegram_engagement_summary, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/telegram-engagement: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/cross-market", methods=["GET", "POST"])
async def get_cross_market(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    try:
        return await asyncio.to_thread(bq_service.get_cross_market, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/cross-market: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/competitors", methods=["GET", "POST"])
async def get_competitors(request: Request):
    data = await _extract_request_data(request)
    filters = sanitize_filters(_extract_filters_from_payload(data))
    try:
        return await asyncio.to_thread(bq_service.get_competitor_signals, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/competitors: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/advertiser-performance", methods=["GET", "POST"])
@app.api_route("/api/dashboard/telegram-performance", methods=["GET", "POST"])
async def get_advertiser_performance(request: Request):
    filters = {}
    if request.method == "POST":
        try:
            body = await request.json()
            filters = body if isinstance(body, dict) else {}
        except Exception:
            filters = {}
    else:
        filters = dict(request.query_params)
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_advertiser_performance, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/advertiser-performance: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/dashboard/telegram-post/{post_id:path}")
async def get_telegram_post(post_id: str):
    try:
        res = await asyncio.to_thread(bq_service.get_telegram_post_detail, post_id)
        if not res.get("found", True):
            raise HTTPException(status_code=404, detail=res.get("error", "Post not found"))
        return res
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error in /api/dashboard/telegram-post: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/social-performance", methods=["GET", "POST"])
async def get_social_performance(request: Request):
    filters = {}
    if request.method == "POST":
        try:
            body = await request.json()
            filters = body if isinstance(body, dict) else {}
        except Exception:
            filters = {}
    else:
        filters = dict(request.query_params)
    filters = sanitize_filters(filters)
    try:
        return await asyncio.to_thread(bq_service.get_social_performance_summary, filters)
    except Exception as e:
        print(f"Error in /api/dashboard/social-performance: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/dashboard/social-post/{post_id:path}")
async def get_social_post(post_id: str):
    try:
        res = await asyncio.to_thread(bq_service.get_social_post_detail, post_id)
        return res
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error in /api/dashboard/social-post: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/dashboard/content", methods=["GET", "POST"])
async def get_content(request: Request):
    payload = await _extract_request_data(request)
    filters = sanitize_filters(payload.get("filters") if "filters" in payload else payload)
    page = int(payload.get("page", 1))
    limit = int(payload.get("limit", 50))
    try:
        return await asyncio.to_thread(bq_service.get_content_explorer, filters, page, limit)
    except Exception as e:
        print(f"Error in /api/dashboard/content: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/pipeline-monitor", response_class=FileResponse)
@app.get("/monitor", response_class=FileResponse)
async def serve_pipeline_monitor():
    return FileResponse(os.path.join(TEMPLATES_DIR, "pipeline_monitor.html"), media_type="text/html")


@app.get("/api/monitor/overview")
async def get_pipeline_monitor_overview(
    days: int = Query(default=60, ge=7, le=180),
    include_backfill: bool = Query(default=True),
    run_id: Optional[str] = Query(default=None, max_length=120),
):
    try:
        if run_id:
            payload = await asyncio.to_thread(fetch_monitor_overview, bq_service, days, include_backfill, run_id)
        else:
            payload = await asyncio.to_thread(fetch_monitor_overview, bq_service, days, include_backfill)
        return JSONResponse(content=payload)
    except Exception as e:
        print(f"Error in /api/monitor/overview: {e}")
        raise HTTPException(status_code=500, detail="Failed to load pipeline monitor overview.")


@app.get("/api/monitor/logs")
async def get_pipeline_monitor_logs(
    run_id: Optional[str] = Query(default=None, max_length=120),
    stage: Optional[str] = Query(default="all", max_length=64),
    severity: Optional[str] = Query(default="ALL", max_length=24),
    workflow_execution_id: Optional[str] = Query(default=None, max_length=120),
    started_at: Optional[str] = Query(default=None, max_length=64),
    completed_at: Optional[str] = Query(default=None, max_length=64),
    limit: int = Query(default=80, ge=10, le=200),
):
    try:
        payload = await asyncio.to_thread(
            fetch_pipeline_logs,
            bq_service=bq_service,
            run_id=run_id,
            stage=stage,
            severity=severity or "ALL",
            workflow_execution_id=workflow_execution_id,
            started_at=started_at,
            completed_at=completed_at,
            limit=limit,
        )
        return JSONResponse(content=payload)
    except Exception as e:
        print(f"Error in /api/monitor/logs: {e}")
        raise HTTPException(status_code=500, detail="Failed to load pipeline monitor logs.")


# ---------------------------------------------------------
# Core Dictionary & Resolved Sponsors APIs
# ---------------------------------------------------------

@app.get("/api/dictionary")
async def list_dictionary_entities(
    search: str = "",
    entity_type: str = "",
    industry: str = "",
    parent_status: str = "",
    page: int = 1,
    limit: int = 50,
):
    try:
        return await asyncio.to_thread(
            bq_service.list_dictionary_entities,
            search=search,
            entity_type=entity_type,
            industry=industry,
            parent_status=parent_status,
            page=page,
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/dictionary/{sponsor_id}")
async def get_dictionary_entity(sponsor_id: str):
    try:
        return await asyncio.to_thread(bq_service.get_dictionary_entity, sponsor_id)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/dictionary")
async def create_dictionary_entity(payload: Dict[str, Any]):
    name = payload.get("true_name") or payload.get("canonical_name") or payload.get("normalized_name")
    industry = payload.get("primary_industry") or payload.get("industry") or "Unclassified"
    if not name or not str(name).strip():
        raise HTTPException(status_code=400, detail="Canonical sponsor name (true_name) is required.")
    try:
        res = await asyncio.to_thread(
            bq_service.create_new_sponsor,
            normalized_name=str(name).strip(),
            industry=str(industry).strip(),
            aliases=payload.get("aliases"),
            alias=payload.get("alias"),
            is_event=_parse_optional_bool(payload.get("is_event")),
            confirm_distinct=bool(payload.get("confirm_distinct", False)),
            confirm_is_event=bool(payload.get("confirm_is_event", False)),
            parent_sponsor_id=payload.get("parent_sponsor_id") or payload.get("subsumed_under_id"),
            clear_parent=bool(payload.get("clear_parent", False)),
            entity_type=payload.get("entity_type"),
            legal_name=payload.get("legal_name"),
            sub_industry=payload.get("sub_industry"),
            verification_status=payload.get("verification_status"),
            supporting_evidence=payload.get("supporting_evidence"),
            parent_ids=payload.get("parent_ids"),
            parents=payload.get("parents"),
            run_auto_resolve=bool(payload.get("run_auto_resolve", True)),
        )
        return res
    except ValueError as ve:
        msg = str(ve)
        if getattr(ve, "duplicates", None):
            return JSONResponse(status_code=409, content={"detail": msg, "duplicates": ve.duplicates, "requires_confirmation": True})
        raise HTTPException(status_code=400, detail=msg)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.put("/api/dictionary/{sponsor_id}")
async def update_dictionary_entity(sponsor_id: str, payload: Dict[str, Any]):
    try:
        if "is_event" in payload:
            payload = dict(payload)
            payload["is_event"] = _parse_optional_bool(payload.get("is_event"))
        propagate = bool(payload.get("propagate_metadata", True))
        run_auto = bool(payload.get("run_auto_resolve", True))
        actor = str(payload.get("actor") or "dictionary_user")
        return await asyncio.to_thread(
            bq_service.update_dictionary_entity,
            sponsor_id=sponsor_id,
            data=payload,
            propagate_metadata=propagate,
            run_auto_resolve=run_auto,
            actor=actor,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/dictionary/{sponsor_id}")
async def delete_dictionary_entity(
    sponsor_id: str,
    mode: str = "unresolve",
    replacement_sponsor_id: Optional[str] = None,
):
    try:
        return await asyncio.to_thread(
            bq_service.delete_dictionary_entity,
            sponsor_id=sponsor_id,
            mode=mode,
            replacement_sponsor_id=replacement_sponsor_id,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/dictionary/{sponsor_id}/parents")
async def modify_dictionary_parents(sponsor_id: str, payload: Dict[str, Any]):
    try:
        if "parents" in payload or "parent_ids" in payload:
            parents_res = await asyncio.to_thread(
                bq_service.set_entity_parents,
                child_sponsor_id=sponsor_id,
                parent_ids=payload.get("parent_ids"),
                parents=payload.get("parents"),
            )
            return {"status": "success", "sponsor_id": sponsor_id, "parents": parents_res, "parent_ids": [p["sponsor_id"] for p in parents_res]}
        parent_id = payload.get("parent_sponsor_id") or payload.get("parent_id")
        if not parent_id:
            raise ValueError("parent_sponsor_id (or parents / parent_ids array) is required.")
        parents_res = await asyncio.to_thread(
            bq_service.add_entity_parent,
            child_sponsor_id=sponsor_id,
            parent_sponsor_id=str(parent_id).strip(),
            relationship_type=payload.get("relationship_type"),
            verification_status=payload.get("verification_status") or "VERIFIED",
            supporting_evidence=payload.get("supporting_evidence") or "",
        )
        return {"status": "success", "sponsor_id": sponsor_id, "parents": parents_res, "parent_ids": [p["sponsor_id"] for p in parents_res]}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/dictionary/{sponsor_id}/parents/{parent_id}")
async def remove_dictionary_parent(sponsor_id: str, parent_id: str):
    try:
        parents_res = await asyncio.to_thread(
            bq_service.remove_entity_parent,
            child_sponsor_id=sponsor_id,
            parent_sponsor_id=parent_id,
        )
        return {"status": "success", "sponsor_id": sponsor_id, "parents": parents_res, "parent_ids": [p["sponsor_id"] for p in parents_res]}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/dictionary/merge")
async def merge_dictionary_entities(payload: Dict[str, Any]):
    source_ids = payload.get("source_ids") or []
    target_id = payload.get("target_id") or ""
    try:
        return await asyncio.to_thread(
            bq_service.merge_dictionary_entities,
            source_ids=list(source_ids),
            target_id=str(target_id).strip(),
            propagate_metadata=bool(payload.get("propagate_metadata", True)),
            run_auto_resolve=bool(payload.get("run_auto_resolve", True)),
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/dictionary/auto-resolve")
async def trigger_auto_resolve(payload: Optional[Dict[str, Any]] = None):
    data = payload or {}
    try:
        return await asyncio.to_thread(
            bq_service.auto_resolve_matching_records,
            target_sponsor_ids=data.get("target_sponsor_ids"),
            dry_run=bool(data.get("dry_run", False)),
            actor=str(data.get("actor") or "manual_sweep"),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/review/resolved")
async def list_resolved_sponsors(
    search: str = "",
    sponsor_id: str = "",
    industry: str = "",
    page: int = 1,
    limit: int = 50,
):
    try:
        return await asyncio.to_thread(
            bq_service.list_resolved_content,
            search=search,
            sponsor_id=sponsor_id,
            industry=industry,
            page=page,
            limit=limit,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/review/reset-resolution")
async def reset_resolved_sponsors(payload: Dict[str, Any]):
    try:
        return await asyncio.to_thread(
            bq_service.reset_sponsor_resolution,
            record_ids=payload.get("record_ids"),
            sponsor_id=payload.get("sponsor_id"),
            reason=str(payload.get("reason") or "Reset for re-resolution"),
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
