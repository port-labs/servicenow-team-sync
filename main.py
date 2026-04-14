"""
Sync ServiceNow users and group memberships to Port.

Fetches users from ServiceNow, enriches them with group memberships
from sys_user_grmember, and sends the raw data to a Port webhook
for entity mapping and ingestion.

Configuration is provided via environment variables:
  SERVICENOW_URL            ServiceNow instance URL (required)
  SERVICENOW_USERNAME       ServiceNow username (required)
  SERVICENOW_PASSWORD       ServiceNow password (required)
  PORT_WEBHOOK_INGEST_URL   Port webhook ingest URL (required)
  LOG_LEVEL                 Log level (default: INFO)
"""

import asyncio
import os
import sys

from loguru import logger

from sync import sync


def main() -> None:
    servicenow_url = os.environ.get("SERVICENOW_URL")
    servicenow_username = os.environ.get("SERVICENOW_USERNAME")
    servicenow_password = os.environ.get("SERVICENOW_PASSWORD")
    webhook_url = os.environ.get("PORT_WEBHOOK_INGEST_URL")
    log_level = os.environ.get("LOG_LEVEL", "INFO")

    missing = []
    if not servicenow_url:
        missing.append("SERVICENOW_URL")
    if not servicenow_username:
        missing.append("SERVICENOW_USERNAME")
    if not servicenow_password:
        missing.append("SERVICENOW_PASSWORD")
    if not webhook_url:
        missing.append("PORT_WEBHOOK_INGEST_URL")

    if missing:
        print(f"Missing required environment variables: {', '.join(missing)}")
        sys.exit(1)

    logger.remove()
    logger.add(sys.stderr, level=log_level)

    logger.info("Starting ServiceNow user group sync")
    failures = asyncio.run(
        sync(
            servicenow_url=servicenow_url,
            servicenow_username=servicenow_username,
            servicenow_password=servicenow_password,
            webhook_url=webhook_url,
        )
    )
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
