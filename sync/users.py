from loguru import logger
from clients import ServiceNowClient, PortClient
from utils import extract_display_value, extract_value, to_bool


async def sync_users(
    snow: ServiceNowClient,
    port: PortClient,
    memberships_by_user: dict[str, list[str]],
) -> int:
    """Fetch sys_user, enrich with team memberships, and upsert to Port.

    Returns the number of failed upserts.
    """
    logger.info("Fetching users from sys_user")
    users = await snow.get_paginated(
        "sys_user",
        params={
            "sysparm_display_value": "all",
            "sysparm_exclude_reference_link": "false",
        },
    )
    logger.info(f"Fetched {len(users)} users")

    user_entities = []
    for user in users:
        sys_id = extract_value(user.get("sys_id"))
        name = extract_display_value(user.get("name"))
        email = extract_display_value(user.get("email"))
        username = extract_display_value(user.get("user_name"))
        active = extract_value(user.get("active"))
        teams = memberships_by_user.get(sys_id, [])

        entity: dict = {
            "identifier": sys_id,
            "title": name,
            "properties": {
                "email": email or None,
                "userName": username,
                "active": to_bool(active) if active else None,
            },
            "team": teams,
        }
        user_entities.append(entity)

    logger.info(f"Upserting {len(user_entities)} servicenowUser entities")
    u_ok, u_fail = await port.upsert_entities_batch("servicenowUser", user_entities)
    logger.info(f"servicenowUser results: {u_ok} succeeded, {u_fail} failed")

    return u_fail
