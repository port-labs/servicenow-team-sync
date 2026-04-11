import argparse
import asyncio
import os
import sys

from loguru import logger

from clients.port import PORT_API_URL
from sync import sync


def env_or_required(env_var: str) -> dict:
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


def main() -> None:
    args = parse_args()

    logger.remove()
    logger.add(sys.stderr, level=args.log_level)

    logger.info("Starting ServiceNow team sync")
    failures = asyncio.run(
        sync(
            servicenow_url=args.servicenow_url,
            servicenow_username=args.servicenow_username,
            servicenow_password=args.servicenow_password,
            port_client_id=args.port_client_id,
            port_client_secret=args.port_client_secret,
            port_base_url=args.port_base_url,
        )
    )
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
