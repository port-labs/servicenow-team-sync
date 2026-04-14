from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import httpx
from loguru import logger

from clients.consts import RETRYABLE_STATUS_CODES, MAX_RETRIES, get_retry_delay
from exceptions import (
    ServiceNowConnectionError,
    RecordLimitExceededError,
)

PAGE_SIZE = 100
MAX_RECORDS = 500_000


class ServiceNowClient:
    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.table_url = f"{base_url.rstrip('/')}/api/now/table"
        self.client = httpx.AsyncClient(
            auth=httpx.BasicAuth(username, password),
            timeout=httpx.Timeout(30.0),
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> ServiceNowClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _get_with_retry(
        self, url: str, params: dict | None = None
    ) -> httpx.Response:
        """GET with retry on transient failures.

        Respects the Retry-After header when present. On the final attempt,
        transient errors are not retried - the response is returned as-is
        for the caller to handle via raise_for_status().
        """
        last_response = None
        for attempt in range(MAX_RETRIES):
            last_response = await self.client.get(url, params=params)

            if last_response.status_code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES - 1:
                delay = get_retry_delay(attempt, last_response.headers.get("Retry-After"))
                logger.warning(
                    f"Got {last_response.status_code}, retrying in {delay}s "
                    f"(attempt {attempt + 1}/{MAX_RETRIES})"
                )
                await asyncio.sleep(delay)
                continue

            return last_response

        return last_response

    async def sanity_check(self) -> None:
        response = await self._get_with_retry(
            f"{self.table_url}/sys_user", params={"sysparm_limit": 1}
        )
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            raise ServiceNowConnectionError(
                f"ServiceNow returned non-JSON response ({content_type}). "
                "The instance may be hibernating - wake it at developer.servicenow.com"
            )
        users = response.json()["result"]
        if not users:
            raise ServiceNowConnectionError(
                "ServiceNow returned an empty result. "
                "The configured user may not have permission to read sys_user."
            )
        logger.info(
            f"Sanity check passed - sample user: {users[0].get('first_name', 'N/A')}"
        )

    async def get_paginated(
        self, table: str, params: dict | None = None
    ) -> AsyncIterator[list[dict]]:
        """Yield pages of records from a ServiceNow table.

        Raises RecordLimitExceededError if total records exceed MAX_RECORDS.
        """
        request_params: dict | None = {
            "sysparm_limit": PAGE_SIZE,
            **(params or {}),
        }
        url: str | None = f"{self.table_url}/{table}"
        total = 0

        while url:
            response = await self._get_with_retry(url, params=request_params)
            response.raise_for_status()
            records = response.json()["result"]
            total += len(records)

            if total > MAX_RECORDS:
                raise RecordLimitExceededError(
                    f"Record count for {table} exceeded safety limit of {MAX_RECORDS:,}. "
                    "Aborting to prevent unbounded memory usage."
                )

            logger.info(
                f"Fetched {len(records)} records from {table} (total: {total})"
            )
            yield records

            url = self._extract_next_link(response.headers.get("Link", ""))
            request_params = None

    @staticmethod
    def _extract_next_link(link_header: str) -> str | None:
        for part in link_header.split(","):
            if 'rel="next"' in part:
                return part.split(";")[0].strip().strip("<>")
        return None
