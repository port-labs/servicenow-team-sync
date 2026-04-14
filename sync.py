from __future__ import annotations

import asyncio

import httpx
from loguru import logger

from clients import ServiceNowClient

USER_FIELDS = ",".join([
    "sys_id", "name", "first_name", "last_name", "email", "user_name",
    "title", "department", "company", "manager", "location", "phone",
    "mobile_phone", "active", "vip", "roles", "cost_center",
    "employee_number", "last_login_time", "sys_created_on", "sys_updated_on",
])

MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 5.0
CONCURRENT_REQUESTS = 15
WEBHOOK_BATCH_SIZE = 50


async def _post_to_webhook(
        client: httpx.AsyncClient,
        webhook_url: str,
        payload: dict,
) -> bool:
    """POST a single record to Port's webhook ingest URL with retry.

    Respects the Retry-After header when present. On the final attempt,
    transient errors (429/5xx) fall through to the >= 400 check and are
    logged as warnings rather than retried.
    """
    for attempt in range(MAX_RETRIES):
        response = await client.post(webhook_url, json=payload)

        if response.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
            retry_after = response.headers.get("Retry-After")
            delay = float(retry_after) if retry_after else RETRY_BACKOFF_BASE ** (attempt + 1)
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


async def _send_batch(
        client: httpx.AsyncClient,
        webhook_url: str,
        records: list[dict],
) -> tuple[int, int]:
    """Send a batch of records concurrently. Returns (succeeded, failed)."""
    semaphore = asyncio.Semaphore(CONCURRENT_REQUESTS)

    async def _send(record: dict) -> bool:
        async with semaphore:
            return await _post_to_webhook(client, webhook_url, record)

    results = await asyncio.gather(*[_send(r) for r in records])
    succeeded = sum(results)
    failed = len(results) - succeeded
    return succeeded, failed


async def _send_records(
        client: httpx.AsyncClient,
        webhook_url: str,
        records: list[dict],
) -> tuple[int, int]:
    """Send records to webhook in batches. Returns total (succeeded, failed)."""
    total_ok = 0
    total_fail = 0

    for i in range(0, len(records), WEBHOOK_BATCH_SIZE):
        batch = records[i:i + WEBHOOK_BATCH_SIZE]
        ok, fail = await _send_batch(client, webhook_url, batch)
        total_ok += ok
        total_fail += fail
        logger.info(
            f"Batch {i // WEBHOOK_BATCH_SIZE + 1}: "
            f"{ok} succeeded, {fail} failed "
            f"({total_ok + total_fail}/{len(records)} total)"
        )

    return total_ok, total_fail


async def _build_membership_lookup(snow: ServiceNowClient) -> dict[str, list[dict]]:
    """Fetch sys_user_grmember and build user_sys_id -> [group objects] lookup."""
    logger.info("Fetching memberships from sys_user_grmember")

    lookup: dict[str, list[dict]] = {}
    total = 0
    async for page in snow.get_paginated(
        "sys_user_grmember",
        params={
            "sysparm_display_value": "all",
            "sysparm_fields": "user,group",
        },
    ):
        total += len(page)
        for m in page:
            user_field = m.get("user")
            group_field = m.get("group")
            if not user_field or not group_field:
                continue
            user_id = user_field.get("value", "")
            if not user_id or not group_field.get("display_value"):
                continue
            lookup.setdefault(user_id, []).append(group_field)

    logger.info(f"Fetched {total} memberships, {len(lookup)} users have groups")
    return lookup


def _enrich_users(users: list[dict], memberships_by_user: dict[str, list[dict]]) -> None:
    """Attach __teams to each user record in place.
"""
    for user in users:
        sys_id = user["sys_id"]
        user_id = sys_id["value"] if isinstance(sys_id, dict) else sys_id
        user["__teams"] = memberships_by_user.get(user_id, [])


async def sync(
        servicenow_url: str,
        servicenow_username: str,
        servicenow_password: str,
        webhook_url: str,
) -> int:
    """Fetch ServiceNow users, enrich with team memberships, send to Port webhook."""
    async with (
        ServiceNowClient(servicenow_url, servicenow_username, servicenow_password) as snow,
        httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as webhook_client,
    ):
        logger.info("Running sanity check against ServiceNow instance")
        await snow.sanity_check()

        memberships_by_user = await _build_membership_lookup(snow)

        logger.info("Fetching and sending users from sys_user")
        total_ok = 0
        total_fail = 0

        async for page in snow.get_paginated(
            "sys_user",
            params={
                "sysparm_display_value": "all",
                "sysparm_exclude_reference_link": "false",
                "sysparm_fields": USER_FIELDS,
            },
        ):
            _enrich_users(page, memberships_by_user)
            ok, fail = await _send_records(webhook_client, webhook_url, page)
            total_ok += ok
            total_fail += fail

        logger.info(f"Users sent: {total_ok} succeeded, {total_fail} failed")

        if total_fail:
            logger.warning(f"Sync completed with {total_fail} failures")
        else:
            logger.info("Sync complete - all records sent successfully")

        return total_fail
