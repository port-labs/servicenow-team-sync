from __future__ import annotations

import asyncio

import httpx
from loguru import logger

PORT_API_URL = "https://api.getport.io/v1"

MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0
CONCURRENT_UPSERTS = 15


class PortClient:
    def __init__(self, client_id: str, client_secret: str, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None

    async def close(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> PortClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _authenticate(self) -> None:
        response = await self.client.post(
            f"{self.base_url}/auth/access_token",
            json={"clientId": self._client_id, "clientSecret": self._client_secret},
        )
        response.raise_for_status()
        self._token = response.json()["accessToken"]
        self.client.headers["Authorization"] = f"Bearer {self._token}"
        logger.info("Authenticated with Port API")

    async def _request_with_retry(
        self,
        method: str,
        url: str,
        **kwargs: object,
    ) -> httpx.Response:
        """Make an HTTP request with retry on transient failures and token refresh on 401."""
        if not self._token:
            await self._authenticate()

        for attempt in range(MAX_RETRIES):
            response = await self.client.request(method, url, **kwargs)

            if response.status_code == 401 and attempt < MAX_RETRIES - 1:
                logger.warning("Got 401, refreshing token")
                await self._authenticate()
                continue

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

    async def ensure_blueprint(self, blueprint: dict) -> None:
        identifier = blueprint["identifier"]
        response = await self._request_with_retry(
            "GET", f"{self.base_url}/blueprints/{identifier}"
        )
        if response.status_code == 200:
            logger.info(f"Blueprint '{identifier}' already exists")
            return
        response = await self._request_with_retry(
            "POST", f"{self.base_url}/blueprints", json=blueprint
        )
        response.raise_for_status()
        logger.info(f"Created blueprint '{identifier}'")

    async def upsert_entity(
        self,
        blueprint_id: str,
        entity: dict,
    ) -> bool:
        response = await self._request_with_retry(
            "POST",
            f"{self.base_url}/blueprints/{blueprint_id}/entities",
            params={
                "upsert": "true",
                "merge": "true",
                "create_missing_related_entities": "true",
            },
            json=entity,
        )
        if response.status_code >= 400:
            logger.warning(
                f"Failed to upsert entity '{entity.get('identifier')}': "
                f"{response.status_code} - {response.text}"
            )
            return False
        return True

    async def upsert_entities_batch(
        self,
        blueprint_id: str,
        entities: list[dict],
    ) -> tuple[int, int]:
        semaphore = asyncio.Semaphore(CONCURRENT_UPSERTS)

        async def _upsert(entity: dict) -> bool:
            await semaphore.acquire()
            try:
                return await self.upsert_entity(blueprint_id, entity)
            finally:
                semaphore.release()

        results: list[bool] = list(
            await asyncio.gather(*[_upsert(e) for e in entities])
        )
        succeeded = sum(results)
        failed = len(results) - succeeded
        return succeeded, failed
