from __future__ import annotations

import asyncio

import httpx
from loguru import logger

PAGE_SIZE = 100
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0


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
        """GET with retry on transient failures (429, 5xx)."""
        for attempt in range(MAX_RETRIES):
            response = await self.client.get(url, params=params)

            if response.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
                delay = RETRY_BACKOFF_BASE ** attempt
                logger.warning(
                    f"Got {response.status_code}, retrying in {delay}s "
                    f"(attempt {attempt + 1}/{MAX_RETRIES})"
                )
                await asyncio.sleep(delay)
                continue

            return response

        raise RuntimeError("Unreachable: MAX_RETRIES must be >= 1")

    async def sanity_check(self) -> None:
        response = await self._get_with_retry(
            f"{self.table_url}/sys_user", params={"sysparm_limit": 1}
        )
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            raise RuntimeError(
                f"ServiceNow returned non-JSON response ({content_type}). "
                "The instance may be hibernating - wake it at developer.servicenow.com"
            )
        users = response.json()["result"]
        logger.info(
            f"Sanity check passed - sample user: {users[0].get('first_name', 'N/A')}"
        )

    async def get_paginated(
        self, table: str, params: dict | None = None
    ) -> list[dict]:
        all_records: list[dict] = []
        request_params: dict | None = {
            "sysparm_limit": PAGE_SIZE,
            **(params or {}),
        }
        url: str | None = f"{self.table_url}/{table}"

        while url:
            response = await self._get_with_retry(url, params=request_params)
            response.raise_for_status()
            records = response.json()["result"]
            all_records.extend(records)
            logger.info(
                f"Fetched {len(records)} records from {table} "
                f"(total: {len(all_records)})"
            )
            url = self._extract_next_link(response.headers.get("Link", ""))
            request_params = None

        return all_records

    @staticmethod
    def _extract_next_link(link_header: str) -> str | None:
        for part in link_header.split(","):
            if 'rel="next"' in part:
                return part.split(";")[0].strip().strip("<>")
        return None
