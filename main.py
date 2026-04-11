"""
Sync ServiceNow users and team memberships to Port.

Fetches users from ServiceNow, enriches them with group memberships
from sys_user_grmember, and upserts them as entities in Port with
team associations.

Usage:
    python main.py --servicenow-url https://instance.service-now.com \
                   --servicenow-username admin \
                   --servicenow-password secret \
                   --port-client-id YOUR_CLIENT_ID \
                   --port-client-secret YOUR_CLIENT_SECRET

All arguments can also be provided via environment variables.
See --help for details.
"""

import argparse
import asyncio
import os
import re
import sys
from typing import Any

import httpx
from loguru import logger

PAGE_SIZE = 100
PORT_API_URL = "https://api.getport.io/v1"

# -- Blueprint definitions --------------------------------------------------

GROUP_BLUEPRINT = {
    "identifier": "servicenowGroup",
    "title": "ServiceNow Group",
    "icon": "Service",
    "schema": {
        "properties": {
            "description": {"title": "Description", "type": "string"},
            "isActive": {"title": "Is Active", "type": "boolean"},
            "createdOn": {
                "title": "Created On",
                "type": "string",
                "format": "date-time",
            },
            "createdBy": {"title": "Created By", "type": "string"},
        },
        "required": [],
    },
    "relations": {},
}

USER_BLUEPRINT = {
    "identifier": "servicenowUser",
    "title": "ServiceNow User",
    "icon": "User",
    "ownership": {"type": "Direct"},
    "teamInheritance": {"path": "team"},
    "schema": {
        "properties": {
            "email": {
                "title": "Email",
                "type": "string",
                "format": "email",
            },
            "userName": {"title": "Username", "type": "string"},
            "active": {"title": "Active", "type": "boolean"},
        },
        "required": [],
    },
    "relations": {},
}


# -- ServiceNow client ------------------------------------------------------


class ServiceNowClient:
    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.table_url = f"{base_url.rstrip('/')}/api/now/table"
        self.client = httpx.AsyncClient(
            auth=httpx.BasicAuth(username, password),
            timeout=httpx.Timeout(30.0),
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def sanity_check(self) -> None:
        response = await self.client.get(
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
        self, table: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        all_records: list[dict[str, Any]] = []
        request_params: dict[str, Any] | None = {
            "sysparm_limit": PAGE_SIZE,
            **(params or {}),
        }
        url: str | None = f"{self.table_url}/{table}"

        while url:
            response = await self.client.get(url, params=request_params)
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

    def _extract_next_link(self, link_header: str) -> str | None:
        for part in link_header.split(","):
            if 'rel="next"' in part:
                return part.split(";")[0].strip().strip("<>")
        return None


# -- Port client -------------------------------------------------------------


class PortClient:
    def __init__(self, client_id: str, client_secret: str, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None

    async def close(self) -> None:
        await self.client.aclose()

    async def _authenticate(self) -> None:
        response = await self.client.post(
            f"{self.base_url}/auth/access_token",
            json={"clientId": self._client_id, "clientSecret": self._client_secret},
        )
        response.raise_for_status()
        self._token = response.json()["accessToken"]
        self.client.headers["Authorization"] = f"Bearer {self._token}"
        logger.info("Authenticated with Port API")

    async def ensure_blueprint(self, blueprint: dict[str, Any]) -> None:
        if not self._token:
            await self._authenticate()
        identifier = blueprint["identifier"]
        response = await self.client.get(
            f"{self.base_url}/blueprints/{identifier}"
        )
        if response.status_code == 200:
            logger.info(f"Blueprint '{identifier}' already exists")
            return
        response = await self.client.post(
            f"{self.base_url}/blueprints", json=blueprint
        )
        response.raise_for_status()
        logger.info(f"Created blueprint '{identifier}'")

    async def upsert_entity(
        self,
        blueprint_id: str,
        entity: dict[str, Any],
    ) -> bool:
        if not self._token:
            await self._authenticate()
        response = await self.client.post(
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
        entities: list[dict[str, Any]],
    ) -> tuple[int, int]:
        succeeded = 0
        failed = 0
        for entity in entities:
            if await self.upsert_entity(blueprint_id, entity):
                succeeded += 1
            else:
                failed += 1
        return succeeded, failed


# -- Identifier sanitization -------------------------------------------------


def sanitize_identifier(value: str) -> str:
    sanitized = value.replace(" ", "_")
    sanitized = re.sub(r"[^a-zA-Z0-9_\-.]", "", sanitized)
    return sanitized


def to_iso8601(servicenow_dt: str) -> str | None:
    """Convert ServiceNow datetime '2024-01-15 08:30:00' to ISO 8601."""
    if not servicenow_dt:
        return None
    try:
        return servicenow_dt.replace(" ", "T") + "Z"
    except Exception:
        return None


def to_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return value.lower() == "true"


# -- Sync orchestration -------------------------------------------------------


async def sync(args: argparse.Namespace) -> None:
    snow = ServiceNowClient(
        args.servicenow_url, args.servicenow_username, args.servicenow_password
    )
    port = PortClient(
        args.port_client_id, args.port_client_secret, args.port_base_url
    )

    try:
        logger.info("Running sanity check against ServiceNow instance")
        await snow.sanity_check()

        # Step 1: Ensure blueprints exist
        logger.info("Ensuring blueprints exist in Port")
        await port.ensure_blueprint(GROUP_BLUEPRINT)
        await port.ensure_blueprint(USER_BLUEPRINT)

        # Step 2: Fetch groups and upsert as _team + servicenowGroup entities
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
        g_ok, g_fail = await port.upsert_entities_batch(
            "servicenowGroup", group_entities
        )
        logger.info(f"servicenowGroup results: {g_ok} succeeded, {g_fail} failed")

        # Step 3: Fetch memberships and build lookup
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
            user_id = m["user"]["value"]
            group_name = m["group"]["display_value"]
            memberships_by_user.setdefault(user_id, []).append(
                sanitize_identifier(group_name)
            )
        logger.info(
            f"Built membership lookup: {len(memberships_by_user)} users have groups"
        )

        # Step 4: Fetch users, enrich with teams, upsert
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
            sys_id = (
                user["sys_id"]["value"]
                if isinstance(user["sys_id"], dict)
                else user["sys_id"]
            )
            name = (
                user["name"]["display_value"]
                if isinstance(user.get("name"), dict)
                else user.get("name", "")
            )
            email = (
                user["email"]["display_value"]
                if isinstance(user.get("email"), dict)
                else user.get("email", "")
            )
            username = (
                user["user_name"]["display_value"]
                if isinstance(user.get("user_name"), dict)
                else user.get("user_name", "")
            )
            active = (
                user["active"]["value"]
                if isinstance(user.get("active"), dict)
                else user.get("active", "")
            )

            teams = memberships_by_user.get(sys_id, [])

            entity: dict[str, Any] = {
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

        # Summary
        logger.info(
            f"Sync complete - "
            f"Groups: {g_ok}/{len(group_entities)}, "
            f"Teams: {t_ok}/{len(team_entities)}, "
            f"Users: {u_ok}/{len(user_entities)}"
        )

    finally:
        await snow.close()
        await port.close()


# -- CLI argument parsing -----------------------------------------------------


def env_or_required(env_var: str) -> dict[str, Any]:
    value = os.environ.get(env_var)
    if value:
        return {"default": value}
    return {"required": True}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync ServiceNow users and team memberships to Port",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Environment variables:
  SERVICENOW_URL          ServiceNow instance URL
  SERVICENOW_USERNAME     ServiceNow username
  SERVICENOW_PASSWORD     ServiceNow password
  PORT_CLIENT_ID          Port client ID
  PORT_CLIENT_SECRET      Port client secret
  PORT_BASE_URL           Port API base URL (default: https://api.getport.io/v1)
  LOG_LEVEL               Log level (default: INFO)

Examples:
  # Using command-line arguments
  python main.py --servicenow-url https://dev12345.service-now.com \\
                 --servicenow-username admin \\
                 --servicenow-password secret \\
                 --port-client-id abc123 \\
                 --port-client-secret def456

  # Using environment variables (e.g., in GitHub Actions)
  export SERVICENOW_URL=https://dev12345.service-now.com
  export SERVICENOW_USERNAME=admin
  export SERVICENOW_PASSWORD=secret
  export PORT_CLIENT_ID=abc123
  export PORT_CLIENT_SECRET=def456
  python main.py
""",
    )
    parser.add_argument(
        "--servicenow-url",
        **env_or_required("SERVICENOW_URL"),
        help="ServiceNow instance URL (env: SERVICENOW_URL)",
    )
    parser.add_argument(
        "--servicenow-username",
        **env_or_required("SERVICENOW_USERNAME"),
        help="ServiceNow username (env: SERVICENOW_USERNAME)",
    )
    parser.add_argument(
        "--servicenow-password",
        **env_or_required("SERVICENOW_PASSWORD"),
        help="ServiceNow password (env: SERVICENOW_PASSWORD)",
    )
    parser.add_argument(
        "--port-client-id",
        **env_or_required("PORT_CLIENT_ID"),
        help="Port client ID (env: PORT_CLIENT_ID)",
    )
    parser.add_argument(
        "--port-client-secret",
        **env_or_required("PORT_CLIENT_SECRET"),
        help="Port client secret (env: PORT_CLIENT_SECRET)",
    )
    parser.add_argument(
        "--port-base-url",
        default=os.environ.get("PORT_BASE_URL", PORT_API_URL),
        help="Port API base URL (env: PORT_BASE_URL, default: %(default)s)",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (env: LOG_LEVEL, default: INFO)",
    )
    return parser.parse_args()


# -- Entry point --------------------------------------------------------------


def main() -> None:
    args = parse_args()

    logger.remove()
    logger.add(sys.stderr, level=args.log_level)

    logger.info("Starting ServiceNow team sync")
    asyncio.run(sync(args))
    logger.info("Done")


if __name__ == "__main__":
    main()
