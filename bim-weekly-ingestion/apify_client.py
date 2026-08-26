"""Apify REST API client for triggering task runs and retrieving datasets dynamically."""

from __future__ import annotations

import os
import time
from typing import Any, Tuple

import httpx

APIFY_BASE_URL = "https://api.apify.com/v2"


class ApifyError(Exception):
    """Base exception for Apify client errors."""


class ApifyTaskFailedError(ApifyError):
    """Raised when an Apify actor task run fails, aborts, or times out."""


class ApifyClient:
    """Client for interacting with Apify REST API."""

    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.environ.get("APIFY_API_TOKEN") or os.environ.get("APIFY_TOKEN")
        if not self.token:
            raise ValueError(
                "APIFY_API_TOKEN environment variable is missing. "
                "Ensure Google Secret Manager passes APIFY_API_TOKEN to the container."
            )
        self.client = httpx.Client(timeout=60.0)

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
        """Execute HTTP request with exponential backoff for transient errors."""
        backoff = 2.0
        for attempt in range(1, max_retries + 1):
            try:
                if method.upper() == "GET":
                    resp = self.client.get(url, headers=self._headers())
                elif method.upper() == "POST":
                    resp = self.client.post(url, headers=self._headers(), json=json_data)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                if resp.status_code in (429, 500, 502, 503, 504):
                    print(
                        f"Apify API HTTP {resp.status_code} on attempt {attempt}/{max_retries}. "
                        f"Retrying in {backoff:.1f}s..."
                    )
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue

                return resp
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                print(
                    f"Apify API network error on attempt {attempt}/{max_retries}: {exc}. "
                    f"Retrying in {backoff:.1f}s..."
                )
                time.sleep(backoff)
                backoff *= 2.0

        # Final attempt
        if method.upper() == "GET":
            return self.client.get(url, headers=self._headers())
        return self.client.post(url, headers=self._headers(), json=json_data)

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Fetch task details and saved input configuration."""
        url = f"{APIFY_BASE_URL}/actor-tasks/{task_id}"
        resp = self._request_with_retry("GET", url)
        if resp.status_code != 200:
            raise ApifyError(
                f"Failed to fetch task {task_id}: HTTP {resp.status_code} {resp.text}"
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
                status = poll_data.get("status", status)
                dataset_id = poll_data.get("defaultDatasetId") or dataset_id
                actor_id = poll_data.get("actId") or actor_id
            else:
                print(
                    f"Warning: polling status for run {run_id} returned HTTP {poll_resp.status_code}"
                )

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

        print(
            f"LOG: Publisher: {publisher_name} | Task ID: {task_id} | Run ID: {run_id} | "
            f"Dataset ID: {dataset_id} | Status: {status} | Records Retrieved: {len(items)}"
        )

        run_metadata = {
            "apify_task_id": task_id,
            "apify_run_id": run_id,
            "apify_dataset_id": dataset_id,
            "apify_actor_id": str(actor_id or ""),
        }

        return items, run_metadata
