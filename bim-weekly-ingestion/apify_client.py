"""Apify REST API client for triggering task runs and retrieving datasets dynamically."""

from __future__ import annotations

import os
import time
from typing import Any, Tuple

import httpx

APIFY_BASE_URL = "https://api.apify.com/v2"


class ApifyError(Exception):
    """Base exception for Apify client errors."""


class ApifyAuthError(ApifyError):
    """Raised on HTTP 401/403 Apify authentication or authorization failure (no retry)."""


class ApifyUsageLimitError(ApifyAuthError):
    """Raised when Apify hard or monthly usage limit is reached or platform features are disabled."""

    def __init__(self, message: str, limits_info: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.limits_info = limits_info or {}


class ApifyTaskFailedError(ApifyError):
    """Raised when an Apify actor task run fails, aborts, or times out."""


class ApifyClient:
    """Client for interacting with Apify REST API."""

    def __init__(self, token: str | None = None) -> None:
        self.token = (token or os.environ.get("APIFY_API_TOKEN") or os.environ.get("APIFY_TOKEN") or "").strip()
        if not self.token:
            raise ApifyAuthError(
                "APIFY_API_TOKEN environment variable is missing. "
                "Ensure APIFY_API_TOKEN is configured in the Cloud Run container environment."
            )
        self.client = httpx.Client(timeout=60.0)

    def _sanitize(self, text: str) -> str:
        """Ensure Apify API tokens are never leaked in logs or error messages."""
        if not text:
            return ""
        sanitized = str(text)
        if self.token:
            sanitized = sanitized.replace(self.token, "[REDACTED]")
        return sanitized

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _request_with_retry(
        self,
        method: str,
        url: str,
        json_data: dict[str, Any] | None = None,
        max_retries: int = 4,
    ) -> httpx.Response:
        """Execute HTTP request with bounded retries ONLY for transient errors (429/5xx/network)."""
        backoff = 2.0
        last_exc: Exception | None = None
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
                                f"Apify usage limit reached (HTTP {resp.status_code}){detail} on {url}. "
                                "Check Apify monthly spending cap in Console (Settings -> Billing)."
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
                    print(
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
                print(
                    f"Apify API network error on attempt {attempt}/{max_retries}: "
                    f"{self._sanitize(str(exc))}. Retrying in {backoff:.1f}s..."
                )
                if attempt < max_retries:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue

        if last_exc is not None:
            raise ApifyError(
                self._sanitize(f"Apify API request failed after {max_retries} attempts: {last_exc}")
            ) from last_exc
        raise ApifyError(f"Apify API request failed after {max_retries} attempts.")

    def get_usage_limits(self) -> dict[str, Any]:
        """Fetch Apify account monthly usage, maximum limits, and billing cycle information."""
        url = f"{APIFY_BASE_URL}/users/me/limits"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(
                self._sanitize(f"Failed to fetch Apify usage limits: HTTP {resp.status_code} {resp.text}")
            )
        data = (resp.json() or {}).get("data", {})
        current = data.get("current") or {}
        limits = data.get("limits") or {}
        cycle = data.get("monthlyUsageCycle") or {}

        current_usd = float(current.get("monthlyUsageUsd") or 0.0)
        max_usd = float(limits.get("maxMonthlyUsageUsd")) if limits.get("maxMonthlyUsageUsd") is not None else None
        headroom_usd = (max_usd - current_usd) if max_usd is not None else None

        return {
            "current_monthly_usage_usd": round(current_usd, 2),
            "max_monthly_usage_usd": round(max_usd, 2) if max_usd is not None else None,
            "headroom_usd": round(headroom_usd, 2) if headroom_usd is not None else None,
            "cycle_start_at": cycle.get("startAt"),
            "cycle_end_at": cycle.get("endAt"),
            "raw_limits": data,
        }

    def preflight_check(
        self,
        task_ids: list[str] | None = None,
        verify_tasks: bool = True,
        min_headroom_usd: float = 3.0,
    ) -> dict[str, Any]:
        """Verify Apify authentication, usage limits, and task read access without running any actor."""
        me_resp = self._request_with_retry("GET", f"{APIFY_BASE_URL}/users/me", max_retries=3)
        if me_resp.status_code in (401, 403):
            raise ApifyAuthError(f"Apify token rejected by /users/me: HTTP {me_resp.status_code}")
        if me_resp.status_code != 200:
            raise ApifyError(
                self._sanitize(f"Apify preflight /users/me failed: HTTP {me_resp.status_code} {me_resp.text}")
            )
        me_data = (me_resp.json() or {}).get("data", {})

        # Verify usage limits and spending cap headroom
        limits_info: dict[str, Any] = {}
        try:
            limits_info = self.get_usage_limits()
            current_usd = limits_info.get("current_monthly_usage_usd", 0.0)
            max_usd = limits_info.get("max_monthly_usage_usd")
            headroom_usd = limits_info.get("headroom_usd")
            cycle_end = limits_info.get("cycle_end_at")

            if max_usd is not None and current_usd >= max_usd:
                raise ApifyUsageLimitError(
                    f"Apify monthly usage limit reached: ${current_usd:.2f} >= ${max_usd:.2f} (cap reached). "
                    f"Platform features are disabled by Apify until cycle reset at {cycle_end}. "
                    "Increase maxMonthlyUsageUsd in Apify Console (Settings -> Billing) immediately to resume scrapers.",
                    limits_info=limits_info,
                )

            if headroom_usd is not None and headroom_usd < min_headroom_usd:
                print(
                    f"[WARNING] Apify spending limit headroom is critically low: only ${headroom_usd:.2f} remaining "
                    f"(${current_usd:.2f} used of ${max_usd:.2f} max). Current cycle ends {cycle_end}. "
                    f"If runs exceed this headroom, Apify will block subsequent actor runs with HTTP 403 platform-feature-disabled."
                )
        except (ApifyUsageLimitError, ApifyAuthError):
            raise
        except Exception as lim_err:
            print(f"[WARNING] Could not verify Apify usage limits during preflight: {lim_err}")

        verified_tasks: list[str] = []
        if verify_tasks and task_ids:
            for tid in task_ids:
                self.get_task(tid)
                verified_tasks.append(tid)

        return {
            "username": me_data.get("username"),
            "user_id": me_data.get("id"),
            "tasks_verified": len(verified_tasks),
            "usage_limits": limits_info,
        }

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Fetch task details and saved input configuration."""
        url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(
                self._sanitize(f"Failed to fetch task {task_id}: HTTP {resp.status_code} {resp.text}")
            )
        data = resp.json()
        return data.get("data", {})

    def run_task_and_get_dataset(
        self,
        publisher_name: str,
        task_id: str,
        run_input: dict[str, Any],
        poll_interval_secs: int = 10,
        max_wait_secs: int = 2700,
    ) -> Tuple[list[dict[str, Any]], dict[str, str]]:
        """Run an Apify task using run_input overrides, wait for completion, and retrieve dataset items."""
        task_info = self.get_task(task_id)
        actor_id = task_info.get("actId") or task_info.get("actorId", "")

        run_url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}/runs"
        resp = self._request_with_retry("POST", run_url, json_data=run_input)
        if resp.status_code not in (200, 201):
            raise ApifyError(
                f"Failed to start task run for {task_id}: HTTP {resp.status_code} {resp.text}"
            )

        run_data = resp.json().get("data", {})
        run_id = run_data.get("id")
        dataset_id = run_data.get("defaultDatasetId")
        if not run_id:
            raise ApifyError(f"No run ID returned when starting task {task_id}")

        print(f"[{publisher_name}] Started Apify Task {task_id} -> Run ID: {run_id}")

        start_time = time.time()
        status = run_data.get("status", "RUNNING")
        terminal_data: dict[str, Any] = run_data if isinstance(run_data, dict) else {}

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
            else:
                print(
                    f"Warning: polling status for run {run_id} returned HTTP {poll_resp.status_code}"
                )

        # Ensure final actor run metadata (including usageTotalUsd & stats.durationMillis) is captured
        if terminal_data.get("usageTotalUsd") is None:
            try:
                final_resp = self._request_with_retry("GET", f"{APIFY_BASE_URL}/actor-runs/{run_id}")
                if final_resp.status_code == 200:
                    terminal_data = final_resp.json().get("data", terminal_data) or terminal_data
            except Exception:
                pass

        print(f"[{publisher_name}] Task {task_id} run {run_id} finished with status: {status}")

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

        if status != "SUCCEEDED" and not items:
            raise ApifyTaskFailedError(
                f"Task {task_id} run {run_id} finished with status {status} and returned 0 items."
            )

        if status != "SUCCEEDED":
            print(
                f"Notice: [{publisher_name}] Task {task_id} run {run_id} finished with status {status}, "
                f"retrieved {len(items)} partial items."
            )

        raw_stats = terminal_data.get("stats") if isinstance(terminal_data.get("stats"), dict) else {}
        duration_ms = raw_stats.get("durationMillis") or raw_stats.get("runTimeSecs")
        duration_s: float | None = None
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

        usage_usd: float | None = None
        if terminal_data.get("usageTotalUsd") is not None:
            try:
                usage_usd = round(float(terminal_data["usageTotalUsd"]), 6)
            except (TypeError, ValueError):
                usage_usd = None

        print(
            f"LOG: Publisher: {publisher_name} | Task ID: {task_id} | Run ID: {run_id} | "
            f"Dataset ID: {dataset_id} | Status: {status} | Records Retrieved: {len(items)} | "
            f"UsageUSD: {usage_usd if usage_usd is not None else 'N/A'} | Duration: {duration_s}s"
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
