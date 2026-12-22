"""
Apify REST API client for triggering website task runs and retrieving datasets dynamically.

Guarantees:
- Zero credential leakage: Tokens are strictly sanitized from error messages and logs.
- Bounded retries with exponential backoff for transient HTTP 429/5xx and network errors.
- Immediate fail-fast semantics for HTTP 401/402/403 authentication and usage limit errors.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

import config

logger = logging.getLogger("bim.apify")

APIFY_BASE_URL = "https://api.apify.com/v2"


class ApifyError(Exception):
    """Base exception for Apify client errors."""


class ApifyAuthError(ApifyError):
    """Raised on HTTP 401/403 Apify authentication or authorization failure (no retry)."""


class ApifyUsageLimitError(ApifyAuthError):
    """Raised when Apify hard or monthly usage limit is reached or platform features are disabled."""

    def __init__(self, message: str, limits_info: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.limits_info = limits_info or {}


class ApifyTaskFailedError(ApifyError):
    """Raised when an Apify actor task run fails, aborts, or times out."""


class ApifyClient:
    """Client for interacting with Apify REST API."""

    def __init__(self, token: Optional[str] = None) -> None:
        self.token = (
            token
            or config.APIFY_API_TOKEN
            or os.environ.get("APIFY_API_TOKEN")
            or os.environ.get("APIFY_TOKEN")
            or ""
        ).strip()
        self.client = httpx.Client(timeout=60.0)

    def _sanitize(self, text: str) -> str:
        """Ensure Apify API tokens are never leaked in logs or error messages."""
        if not text:
            return ""
        sanitized = str(text)
        if self.token:
            sanitized = sanitized.replace(self.token, "[REDACTED]")
        return sanitized

    def _headers(self) -> Dict[str, str]:
        if not self.token:
            raise ApifyAuthError(
                "APIFY_API_TOKEN environment variable is missing. "
                "Ensure APIFY_API_TOKEN is configured in the environment."
            )
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _request_with_retry(
        self,
        method: str,
        url: str,
        json_data: Optional[Dict[str, Any]] = None,
        max_retries: int = 4,
    ) -> httpx.Response:
        """Execute HTTP request with bounded retries ONLY for transient errors (429/5xx/network)."""
        backoff = 2.0
        last_exc: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            try:
                if method.upper() == "GET":
                    resp = self.client.get(url, headers=self._headers())
                elif method.upper() == "POST":
                    resp = self.client.post(url, headers=self._headers(), json=json_data)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                if resp.status_code in (401, 402, 403):
                    err_type = ""
                    err_msg = ""
                    try:
                        err_json = resp.json()
                        err_obj = err_json.get("error", {}) if isinstance(err_json, dict) else {}
                        err_type = str(err_obj.get("type", "")).lower()
                        err_msg = str(err_obj.get("message", ""))
                    except Exception:
                        pass

                    if "limit" in err_type or "limit" in err_msg.lower() or "feature-disabled" in err_type:
                        detail = f": {err_msg}" if err_msg else ""
                        raise ApifyUsageLimitError(
                            self._sanitize(
                                f"Apify usage limit reached (HTTP {resp.status_code}){detail} on {url}."
                            ),
                            limits_info={"error_type": err_type, "error_message": err_msg},
                        )
                    raise ApifyAuthError(
                        self._sanitize(
                            f"Apify authentication/authorization failed with HTTP {resp.status_code} on {url}."
                            + (f" Details: {err_msg}" if err_msg else "")
                        )
                    )

                if resp.status_code in (429, 500, 502, 503, 504):
                    logger.warning(
                        f"Apify API HTTP {resp.status_code} on attempt {attempt}/{max_retries}. "
                        f"Retrying in {backoff:.1f}s..."
                    )
                    if attempt < max_retries:
                        time.sleep(backoff)
                        backoff *= 2.0
                        continue
                    return resp

                return resp
            except ApifyAuthError:
                raise
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                logger.warning(
                    f"Apify API network error on attempt {attempt}/{max_retries}: {self._sanitize(str(exc))}. "
                    f"Retrying in {backoff:.1f}s..."
                )
                if attempt < max_retries:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                raise ApifyError(
                    self._sanitize(f"Apify API request failed after {max_retries} attempts: {exc}")
                ) from exc

        if last_exc:
            raise ApifyError(
                self._sanitize(f"Apify API request failed after {max_retries} attempts: {last_exc}")
            ) from last_exc
        raise ApifyError(self._sanitize(f"Apify API request to {url} failed unexpectedly"))

    def preflight_check(
        self,
        task_ids: List[str],
        verify_tasks: bool = True,
    ) -> Dict[str, Any]:
        """Validates credentials and task configurations before pipeline execution."""
        user_resp = self._request_with_retry("GET", f"{APIFY_BASE_URL}/users/me")
        if user_resp.status_code != 200:
            raise ApifyAuthError(
                f"Apify preflight check failed: HTTP {user_resp.status_code} {user_resp.text}"
            )
        user_data = user_resp.json().get("data", {})
        username = user_data.get("username", "unknown")

        missing_tasks = []
        if verify_tasks:
            for task_id in task_ids:
                resp = self._request_with_retry("GET", f"{APIFY_BASE_URL}/actor-tasks/{task_id}")
                if resp.status_code != 200:
                    missing_tasks.append(task_id)

        if missing_tasks:
            raise ApifyError(f"Preflight check: task(s) not found or inaccessible: {missing_tasks}")

        return {
            "username": username,
            "tasks_verified": len(task_ids) - len(missing_tasks),
            "status": "READY",
        }

    def get_task(self, task_id: str) -> Dict[str, Any]:
        """Fetch saved task configuration."""
        url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(f"Failed to get task {task_id}: HTTP {resp.status_code} {resp.text}")
        data = resp.json().get("data", {})
        return data

    def run_task_and_get_dataset(
        self,
        publisher_name: str,
        task_id: str,
        run_input: Optional[Dict[str, Any]] = None,
        max_wait_secs: int = 1800,
        poll_interval_secs: int = 15,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Start task run, poll for completion, and return dataset items and run metadata."""
        start_url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}/runs"
        logger.info(f"[{publisher_name}] Triggering Apify Task {task_id}...")
        start_resp = self._request_with_retry("POST", start_url, json_data=run_input)
        if start_resp.status_code not in (200, 201):
            raise ApifyError(
                f"Failed to start task {task_id}: HTTP {start_resp.status_code} {start_resp.text}"
            )

        run_data = start_resp.json().get("data", {})
        run_id = run_data.get("id")
        actor_id = run_data.get("actId")
        dataset_id = run_data.get("defaultDatasetId")
        if not run_id:
            raise ApifyError(f"No run ID returned when starting task {task_id}")

        logger.info(f"[{publisher_name}] Started Apify Task {task_id} -> Run ID: {run_id}")

        start_time = time.time()
        status = run_data.get("status", "RUNNING")
        terminal_data: Dict[str, Any] = run_data if isinstance(run_data, dict) else {}

        while status in ("READY", "RUNNING"):
            elapsed = time.time() - start_time
            if elapsed > max_wait_secs:
                raise ApifyTaskFailedError(
                    f"Task {task_id} run {run_id} timed out after {max_wait_secs} seconds"
                )

            time.sleep(poll_interval_secs)
            poll_url = f"{APIFY_BASE_URL}/actor-runs/{run_id}"
            poll_resp = self._request_with_retry("GET", poll_url)
            if poll_resp.status_code == 200:
                poll_data = poll_resp.json().get("data", {})
                terminal_data = poll_data
                status = poll_data.get("status", status)
                dataset_id = poll_data.get("defaultDatasetId") or dataset_id
                actor_id = poll_data.get("actId") or actor_id

        logger.info(f"[{publisher_name}] Task {task_id} run {run_id} finished with status: {status}")

        if status not in ("SUCCEEDED", "ABORTED", "TIMED-OUT"):
            raise ApifyTaskFailedError(
                f"Task {task_id} run {run_id} finished with non-success status: {status}"
            )

        if not dataset_id:
            raise ApifyError(f"No defaultDatasetId returned for run {run_id}")

        dataset_url = f"{APIFY_BASE_URL}/datasets/{dataset_id}/items?clean=true"
        items_resp = self._request_with_retry("GET", dataset_url)
        if items_resp.status_code != 200:
            raise ApifyError(
                f"Failed to fetch dataset items for {dataset_id}: HTTP {items_resp.status_code} {items_resp.text}"
            )

        items = items_resp.json()
        if not isinstance(items, list):
            items = []

        raw_stats = terminal_data.get("stats") if isinstance(terminal_data.get("stats"), dict) else {}
        duration_ms = raw_stats.get("durationMillis") or raw_stats.get("runTimeSecs")
        duration_s: Optional[float] = None
        if raw_stats.get("durationMillis") is not None:
            try:
                duration_s = round(float(raw_stats["durationMillis"]) / 1000.0, 2)
            except (TypeError, ValueError):
                duration_s = None
        elif raw_stats.get("runTimeSecs") is not None:
            try:
                duration_s = round(float(raw_stats["runTimeSecs"]), 2)
            except (TypeError, ValueError):
                duration_s = None
        if duration_s is None:
            duration_s = round(time.time() - start_time, 2)

        usage_usd: Optional[float] = None
        if terminal_data.get("usageTotalUsd") is not None:
            try:
                usage_usd = round(float(terminal_data["usageTotalUsd"]), 6)
            except (TypeError, ValueError):
                usage_usd = None

        logger.info(
            f"Publisher: {publisher_name} | Task ID: {task_id} | Run ID: {run_id} | "
            f"Dataset ID: {dataset_id} | Status: {status} | Items: {len(items)} | Duration: {duration_s}s"
        )

        run_metadata = {
            "apify_task_id": task_id,
            "apify_run_id": run_id,
            "apify_dataset_id": dataset_id,
            "apify_actor_id": str(actor_id or ""),
            "apify_status": status,
            "usage_usd": usage_usd,
            "duration_s": duration_s,
            "started_at": terminal_data.get("startedAt"),
            "finished_at": terminal_data.get("finishedAt"),
        }

        return items, run_metadata

    def get_dataset_items(self, dataset_id: str) -> List[Dict[str, Any]]:
        """Fetch items from an existing dataset ID."""
        url = f"{APIFY_BASE_URL}/datasets/{dataset_id}/items?clean=true"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(f"Failed to fetch dataset items for {dataset_id}: HTTP {resp.status_code} {resp.text}")
        items = resp.json()
        return items if isinstance(items, list) else []

    def get_last_run_dataset(self, task_id: str) -> List[Dict[str, Any]]:
        """Fetch dataset items from the last successful run of an actor task."""
        url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}/runs/last/dataset/items?clean=true"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(f"Failed to fetch last run dataset for task {task_id}: HTTP {resp.status_code} {resp.text}")
        items = resp.json()
        return items if isinstance(items, list) else []
