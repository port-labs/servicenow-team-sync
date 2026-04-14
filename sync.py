from __future__ import annotations
from loguru import logger

from clients import ServiceNowClient, PortWebhookClient

USER_FIELDS = ",".join([
    "sys_id", "name", "first_name", "last_name", "email", "user_name",
    "title", "department", "company", "manager", "location", "phone",
    "mobile_phone", "active", "vip", "roles", "cost_center",
    "employee_number", "last_login_time", "sys_created_on", "sys_updated_on",
])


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
    """Attach __teams to each user record in place."""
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
        PortWebhookClient(webhook_url) as port,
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
            ok, fail = await port.send_records(page)
            total_ok += ok
            total_fail += fail

        logger.info(f"Users sent: {total_ok} succeeded, {total_fail} failed")

        if total_fail:
            logger.warning(f"Sync completed with {total_fail} failures")
        else:
            logger.info("Sync complete - all records sent successfully")

        return total_fail
