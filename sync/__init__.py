from loguru import logger

from blueprints import GROUP_BLUEPRINT, USER_BLUEPRINT
from clients import ServiceNowClient, PortClient
from sync.groups import build_membership_lookup, sync_groups
from sync.users import sync_users


async def sync(
    servicenow_url: str,
    servicenow_username: str,
    servicenow_password: str,
    port_client_id: str,
    port_client_secret: str,
    port_base_url: str,
) -> int:
    """Run the full ServiceNow -> Port sync. Returns total failed upserts."""
    async with (
        ServiceNowClient(
            servicenow_url, servicenow_username, servicenow_password
        ) as snow,
        PortClient(port_client_id, port_client_secret, port_base_url) as port,
    ):
        logger.info("Running sanity check against ServiceNow instance")
        await snow.sanity_check()

        logger.info("Ensuring blueprints exist in Port")
        await port.ensure_blueprint(GROUP_BLUEPRINT)
        await port.ensure_blueprint(USER_BLUEPRINT)

        group_failures = await sync_groups(snow, port)
        memberships_by_user = await build_membership_lookup(snow)
        user_failures = await sync_users(snow, port, memberships_by_user)

        total_failures = group_failures + user_failures
        if total_failures:
            logger.warning(f"Sync completed with {total_failures} failed upserts")
        else:
            logger.info("Sync complete - all entities upserted successfully")

        return total_failures
