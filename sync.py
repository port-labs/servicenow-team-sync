from __future__ import annotations

import asyncio

import httpx
from loguru import logger

from clients import ServiceNowClient

BATCH_SIZE = 100
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0


async def _post_to_webhook(
        client: httpx.AsyncClient,
        webhook_url: str,
        payload: dict,
) -> bool:
    """POST a single record to Port's webhook ingest URL with retry."""
    for attempt in range(MAX_RETRIES):
        response = await client.post(webhook_url, json=payload)

        if response.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
            delay = RETRY_BACKOFF_BASE ** attempt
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
        record_type: str,
) -> tuple[int, int]:
    """Send a list of records to the webhook. Returns (succeeded, failed)."""
    semaphore = asyncio.Semaphore(15)

    async def _send(record: dict) -> bool:
        async with semaphore:
            payload = {"type": record_type, "operation": "upsert", "data": record}
            return await _post_to_webhook(client, webhook_url, payload)

    results = list(await asyncio.gather(*[_send(r) for r in records]))
    succeeded = sum(results)
    failed = len(results) - succeeded
    return succeeded, failed


async def sync(
        servicenow_url: str,
        servicenow_username: str,
        servicenow_password: str,
        webhook_url: str,
) -> int:
    """Fetch ServiceNow data, enrich users with teams, and send to Port webhook."""
    async with (
        ServiceNowClient(servicenow_url, servicenow_username, servicenow_password) as snow,
        httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as webhook_client,
    ):
        logger.info("Running sanity check against ServiceNow instance")
        await snow.sanity_check()

        # Step 1: Fetch groups and send as raw group records
        logger.info("Fetching groups from sys_user_group")
        groups = await snow.get_paginated(
            "sys_user_group",
            params={
                "sysparm_display_value": "true",
                "sysparm_exclude_reference_link": "false",
            },
        )
        logger.info(f"Fetched {len(groups)} groups")

        g_ok, g_fail = await _send_batch(webhook_client, webhook_url, groups, "group")
        logger.info(f"Groups sent: {g_ok} succeeded, {g_fail} failed")

        # Step 2: Fetch memberships and build lookup
        logger.info("Fetching memberships from sys_user_grmember")
        memberships = await snow.get_paginated(
            "sys_user_grmember",
            params={
                "sysparm_display_value": "all",
                "sysparm_fields": "user,group",
            },
        )
        logger.info(f"Fetched {len(memberships)} membership records")

        memberships_by_user: dict[str, list[dict]] = {}
        for m in memberships:
            user_field = m.get("user")
            group_field = m.get("group")
            if not user_field or not group_field:
                continue
            user_id = user_field.get("value", "")
            if not user_id:
                continue
            memberships_by_user.setdefault(user_id, []).append(group_field)

        logger.info(f"Built membership lookup: {len(memberships_by_user)} users have groups")

        # Step 3: Fetch users, enrich with __teams, send raw
        logger.info("Fetching users from sys_user")
        users = await snow.get_paginated(
            "sys_user",
            params={
                "sysparm_display_value": "all",
                "sysparm_exclude_reference_link": "false",
            },
        )
        logger.info(f"Fetched {len(users)} users")

        for user in users:
            sys_id = user["sys_id"]
            user_id = sys_id["value"] if isinstance(sys_id, dict) else sys_id
            user["__teams"] = memberships_by_user.get(user_id, [])

        u_ok, u_fail = await _send_batch(webhook_client, webhook_url, users, "user")
        logger.info(f"Users sent: {u_ok} succeeded, {u_fail} failed")

        total_failures = g_fail + u_fail
        if total_failures:
            logger.warning(f"Sync completed with {total_failures} failures")
        else:
            logger.info("Sync complete - all records sent successfully")

        return total_failures



