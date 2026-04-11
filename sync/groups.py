from loguru import logger

from clients import ServiceNowClient, PortClient
from utils import sanitize_identifier, to_iso8601, to_bool


async def sync_groups(snow: ServiceNowClient, port: PortClient) -> int:
    """Fetch sys_user_group and upsert as _team + servicenowGroup entities.

    Returns the total number of failed upserts.
    """
    logger.info("Fetching groups from sys_user_group")
    groups = await snow.get_paginated(
        "sys_user_group",
        params={
            "sysparm_display_value": "true",
            "sysparm_exclude_reference_link": "false",
        },
    )
    logger.info(f"Fetched {len(groups)} groups")

    team_entities = []
    group_entities = []
    for group in groups:
        team_id = sanitize_identifier(group.get("name", ""))
        if not team_id:
            continue
        team_entities.append(
            {
                "identifier": team_id,
                "title": group.get("name", ""),
                "properties": {},
            }
        )
        group_entities.append(
            {
                "identifier": group["sys_id"],
                "title": group.get("name", ""),
                "properties": {
                    "description": group.get("description", ""),
                    "isActive": to_bool(group.get("active", "false")),
                    "createdOn": to_iso8601(group.get("sys_created_on", "")),
                    "createdBy": group.get("sys_created_by", ""),
                },
            }
        )

    logger.info(f"Upserting {len(team_entities)} _team entities")
    t_ok, t_fail = await port.upsert_entities_batch("_team", team_entities)
    logger.info(f"_team results: {t_ok} succeeded, {t_fail} failed")

    logger.info(f"Upserting {len(group_entities)} servicenowGroup entities")
    g_ok, g_fail = await port.upsert_entities_batch("servicenowGroup", group_entities)
    logger.info(f"servicenowGroup results: {g_ok} succeeded, {g_fail} failed")

    return t_fail + g_fail


async def build_membership_lookup(
    snow: ServiceNowClient,
) -> dict[str, list[str]]:
    """Fetch sys_user_grmember and build a user_sys_id -> [team_name] lookup."""
    logger.info("Fetching memberships from sys_user_grmember")
    memberships = await snow.get_paginated(
        "sys_user_grmember",
        params={
            "sysparm_display_value": "all",
            "sysparm_fields": "user,group",
        },
    )
    logger.info(f"Fetched {len(memberships)} membership records")

    memberships_by_user: dict[str, list[str]] = {}
    for m in memberships:
        user_field = m.get("user")
        group_field = m.get("group")
        if not user_field or not group_field:
            logger.warning(
                f"Skipping membership record with missing user or group: {m}"
            )
            continue

        user_id = user_field.get("value", "")
        group_name = group_field.get("display_value", "")
        if not user_id or not group_name:
            logger.warning(
                f"Skipping membership with empty user_id or group_name: {m}"
            )
            continue

        team_id = sanitize_identifier(group_name)
        if not team_id:
            continue

        memberships_by_user.setdefault(user_id, []).append(team_id)

    logger.info(
        f"Built membership lookup: {len(memberships_by_user)} users have groups"
    )
    return memberships_by_user
