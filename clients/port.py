from __future__ import annotations

import asyncio

import httpx
from loguru import logger

from clients.consts import RETRYABLE_STATUS_CODES, MAX_RETRIES, get_retry_delay

CONCURRENT_REQUESTS = 15
WEBHOOK_BATCH_SIZE = 50


class PortWebhookClient:
    def __init__(self, webhook_url: str) -> None:
        self.webhook_url = webhook_url
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))

    async def close(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> PortWebhookClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def _post_with_retry(self, payload: dict) -> bool:
        """POST a single record to Port's webhook ingest URL with retry.

        Respects the Retry-After header when present. On the final attempt,
        transient errors fall through to the >= 400 check and are logged
        as warnings rather than retried.
        """
        for attempt in range(MAX_RETRIES):
            response = await self.client.post(self.webhook_url, json=payload)

            if response.status_code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES - 1:
                delay = get_retry_delay(attempt, response.headers.get("Retry-After"))
                logger.warning(
                    f"Webhook returned {response.status_code}, retrying in {delay}s "
                    f"(attempt {attempt + 1}/{MAX_RETRIES})"
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                logger.warning(
                    f"Webhook rejected payload: {response.status_code} - {response.text}"
                )
                return False
            return True

        return False

    async def _send_batch(self, records: list[dict]) -> tuple[int, int]:
        """Send a batch of records concurrently. Returns (succeeded, failed)."""
        semaphore = asyncio.Semaphore(CONCURRENT_REQUESTS)

        async def _send(record: dict) -> bool:
            async with semaphore:
                return await self._post_with_retry(record)

        results = await asyncio.gather(*[_send(r) for r in records])
        succeeded = sum(results)
        failed = len(results) - succeeded
        return succeeded, failed

    async def send_records(self, records: list[dict]) -> tuple[int, int]:
        """Send records to webhook in batches. Returns total (succeeded, failed)."""
        total_ok = 0
        total_fail = 0

        for i in range(0, len(records), WEBHOOK_BATCH_SIZE):
            batch = records[i:i + WEBHOOK_BATCH_SIZE]
            ok, fail = await self._send_batch(batch)
            total_ok += ok
            total_fail += fail
            logger.info(
                f"Batch {i // WEBHOOK_BATCH_SIZE + 1}: "
                f"{ok} succeeded, {fail} failed "
                f"({total_ok + total_fail}/{len(records)} total)"
            )

        return total_ok, total_fail
