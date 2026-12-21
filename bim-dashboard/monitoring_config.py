"""Centralized pricing, source inventory, schedule, and anomaly thresholds for Pipeline Monitor."""
from __future__ import annotations

from typing import Any

# Vertex AI Standard On-Demand Pricing (https://cloud.google.com/vertex-ai/generative-ai/pricing)
# Pricing values reviewed November 2026. Update this block whenever GCP pricing changes.
VERTEX_PRICING_VERSION = "2026-11"
GEMINI_PRICING_BY_MODEL: dict[str, dict[str, Any]] = {
    "gemini-2.5-flash": {
        "input_per_1m_usd": 0.30,
        "output_per_1m_usd": 2.50,  # includes text output + thinking tokens on Vertex AI
        "cached_input_per_1m_usd": 0.03,
        "grounding_per_1k_prompts_usd": 35.00,  # $0.035 per billed grounded prompt returning web links
        "grounding_daily_free_prompts": 1500,  # shared daily free pool across Gemini Flash models
        "basis": "Estimated from Vertex AI standard rate card",
    },
}

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

# BigQuery On-Demand Analysis Pricing (asia-southeast1)
BIGQUERY_ON_DEMAND_USD_PER_TIB = 6.25
BIGQUERY_BYTES_PER_TIB = 1024**4

# Weekly Production Schedule (SGT = UTC+8)
WEEKLY_SCHEDULE_DAY_OF_WEEK = 0  # Monday (0 = Monday in Python datetime.weekday())
WEEKLY_SCHEDULE_HOUR_SGT = 0
WEEKLY_SCHEDULE_MINUTE_SGT = 0
WEEKLY_COMPLETION_GRACE_MINUTES = 180  # Flag missed run if no scheduled run started by 03:00 SGT Monday

# Operational Anomaly & Baseline Thresholds
BASELINE_MIN_WEEKS = 3
BASELINE_LOOKBACK_WEEKS = 8
BASELINE_VOLUME_DROP_RATIO = 0.50
BASELINE_MIN_MEDIAN_FOR_DROP = 4
ZERO_RECORD_BASELINE_MIN_MEDIAN = 3
MISSING_SPONSOR_WARNING_RATIO = 0.30
MISSING_SPONSOR_MIN_RECORDS = 5
INVALID_DATE_WARNING_RATIO = 0.20
INVALID_DATE_MIN_SAMPLES = 5
HIGH_REVIEW_RATE_RATIO = 0.40
HIGH_REVIEW_MIN_PROCESSED = 10
HIGH_UNRESOLVED_RATIO = 0.20
REVIEW_BACKLOG_WARNING_THRESHOLD = 25

# Cloud Billing BigQuery Export Status (verified against asiaone-generative-ai project datasets)
GCP_BILLING_ACCOUNT_ID = "017F5E-B01248-BB07B5"
GCP_BILLING_EXPORT_CONFIGURED = False
GCP_BILLING_STATUS_NOTE = (
    "Cloud Billing BigQuery export is not configured in project asiaone-generative-ai. "
    "Shared GCP invoice totals (Cloud Run compute, Cloud Workflows, Cloud Storage, net Vertex AI discounts) "
    "cannot be retrieved automatically."
)

# Aspirational weekly human-review rate benchmark (accuracy always takes priority over forcing auto-match)
REVIEW_RATE_TARGET_LOW_PCT = 5.0
REVIEW_RATE_TARGET_HIGH_PCT = 10.0

REVIEW_REASON_LABELS: dict[str, str] = {
    "genuine_new_sponsor": "Genuine New Sponsor (Not Yet in Dictionary)",
    "missing_original_sponsor": "Missing Original Sponsor Extraction",
    "missing_sponsorship_evidence": "Missing Sponsorship Evidence",
    "existing_matching_difficulty": "Existing Sponsor Matching Difficulty",
    "ambiguous_identity": "Ambiguous Sponsor Identity",
    "gemini_or_grounding_failure": "Gemini / Grounding Failure",
}

# Canonical 11 BIM Ingestion Sources (AsiaOne pinned first)
EXPECTED_SOURCES: list[dict[str, str]] = [
    {"publisher": "AsiaOne", "source_type": "website", "task_ref": "asiaone-branded-content-scraper"},
    {"publisher": "The Straits Times", "source_type": "website", "task_ref": "straitstimes-branded-content-scraper"},
    {"publisher": "CNA", "source_type": "website", "task_ref": "cna-branded-content-scraper"},
    {"publisher": "Mothership", "source_type": "website", "task_ref": "mothership-branded-content-scraper"},
    {"publisher": "The Business Times", "source_type": "website", "task_ref": "businesstimes-branded-content-scraper"},
    {"publisher": "MustShareNews", "source_type": "website", "task_ref": "mustsharenews-branded-content-scraper"},
    {"publisher": "Vulcan Post", "source_type": "website", "task_ref": "vulcanpost-branded-content-scraper"},
    {"publisher": "RICE Media", "source_type": "website", "task_ref": "ricemedia-branded-content-scraper"},
    {"publisher": "8days", "source_type": "website", "task_ref": "8days-branded-content-scraper"},
    {"publisher": "Meta Ads", "source_type": "meta", "task_ref": "meta-ad-library-task"},
    {"publisher": "Telegram", "source_type": "telegram", "task_ref": "telegram-channel-scraper"},
]

LEGACY_UNEXPECTED_METHODS: frozenset[str] = frozenset(
    {"stage1_exact", "stage3_accepted_existing", "stage3_assigned", "blank_sponsor"}
)

MONITOR_STAGE_DEFS: tuple[dict[str, Any], ...] = (
    {
        "id": "trigger",
        "name": "Trigger",
        "short_label": "Trigger",
        "icon": "play",
        "description": "Cloud Scheduler Monday 00:00 SGT workflow trigger or manual backfill launch.",
        "depends_on": [],
        "log_resource": "workflows.googleapis.com/Workflow",
        "log_job_name": "bim-weekly-orchestration",
    },
    {
        "id": "apify_preflight",
        "name": "Apify Preflight",
        "short_label": "Preflight",
        "icon": "shield-check",
        "description": "Validates Apify API token access and required actor/task accessibility before scraping.",
        "depends_on": ["trigger"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-weekly-ingestion",
    },
    {
        "id": "source_scrapers",
        "name": "Source Scrapers",
        "short_label": "Scrapers",
        "icon": "globe",
        "description": "Collects branded content across 9 publisher websites plus Meta Ads and Telegram channels.",
        "depends_on": ["apify_preflight"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-weekly-ingestion",
    },
    {
        "id": "huginn_discovery",
        "name": "Huginn Discovery & URL Connector",
        "short_label": "Huginn Discovery",
        "icon": "git-branch",
        "description": "Read-only supplementary article discovery and post-to-article URL connector against Huginn BigQuery.",
        "depends_on": ["source_scrapers"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-weekly-ingestion",
    },
    {
        "id": "bigquery_ingestion",
        "name": "BigQuery Ingestion",
        "short_label": "BQ Merge",
        "icon": "database",
        "description": "Filters, deduplicates, normalizes, and merges eligible records into branded_content.sponsors.",
        "depends_on": ["source_scrapers", "huginn_discovery"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-weekly-ingestion",
    },
    {
        "id": "classifier",
        "name": "BIM V2.2 Classifier",
        "short_label": "Classifier",
        "icon": "cpu",
        "description": "Runs BIMV22Matcher sponsor matching, Vertex AI Gemini grounding recovery, and industry assignment.",
        "depends_on": ["bigquery_ingestion"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-industry-classifier",
    },
    {
        "id": "review_routing",
        "name": "Review Routing",
        "short_label": "Review Queue",
        "icon": "flag",
        "description": "Routes uncertain, missing-sponsor, or newly discovered sponsor rows into dashboard_review.",
        "depends_on": ["classifier"],
        "log_resource": "cloud_run_job",
        "log_job_name": "bim-industry-classifier",
    },
    {
        "id": "dashboard_availability",
        "name": "Dashboard Availability",
        "short_label": "Dashboard",
        "icon": "activity",
        "description": "Verifies live BIM web dashboard service and BigQuery serving view availability.",
        "depends_on": ["bigquery_ingestion", "review_routing"],
        "log_resource": "cloud_run_revision",
        "log_job_name": "bim-dashboard",
    },
)

MONITOR_STAGE_NAMES: tuple[str, ...] = tuple(s["name"] for s in MONITOR_STAGE_DEFS)
