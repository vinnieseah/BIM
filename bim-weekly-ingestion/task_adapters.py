"""Task-Specific Date Adapters and Run Input Preparation for BIM Ingestion Pipeline."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Dict
from config import META_TASK_ID, TELEGRAM_TASK_ID, SGT_TZ


def build_adapted_task_input(
    task_id: str,
    saved_input: Dict[str, Any],
    window_start: datetime,
    window_end: datetime,
) -> Dict[str, Any]:
    """Fetch saved input, deep-copy it, and inject temporary run inputs without overwriting saved task settings."""
    run_input = copy.deepcopy(saved_input or {})

    # Convert window datetimes to SGT string format
    start_sgt = window_start.astimezone(SGT_TZ)
    end_sgt = window_end.astimezone(SGT_TZ)

    start_iso_sgt = start_sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    end_iso_sgt = end_sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00")

    if task_id == META_TASK_ID:
        # Meta Ads Task accepts date-only YYYY-MM-DD strings
        run_input["startDate"] = start_sgt.strftime("%Y-%m-%d")
        run_input["endDate"] = end_sgt.strftime("%Y-%m-%d")
    elif task_id == TELEGRAM_TASK_ID:
        # Telegram Task accepts date-only YYYY-MM-DD string for channelAfterDate
        run_input["channelAfterDate"] = start_sgt.strftime("%Y-%m-%d")
    else:
        # Website Tasks: Inject customData window fields
        custom_data = run_input.setdefault("customData", {})
        if not isinstance(custom_data, dict):
            custom_data = {}
            run_input["customData"] = custom_data

        custom_data["windowStart"] = start_iso_sgt
        custom_data["windowEnd"] = end_iso_sgt
        custom_data["windowTimezone"] = "Asia/Singapore"
        custom_data["windowEndExclusive"] = True

    return run_input
