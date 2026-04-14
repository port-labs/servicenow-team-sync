"""
Stress test for the ServiceNow user group sync webhook pipeline.

Generates fake ServiceNow user records and sends them through the same
webhook sending logic to measure throughput, memory, and rate limit handling.

Usage:
    # Against the real Port webhook (test actual throughput + rate limits)
    python tests/stress_test.py --webhook-url https://ingest.getport.io/XXX --users 10000

    # Against a local mock server that simulates 429s
    python tests/stress_test.py --mock-server --users 20000 --rate-limit-pct 10

    # Quick dry run (no sending, just measures generation + enrichment)
    python tests/stress_test.py --dry-run --users 50000
"""

import argparse
import asyncio
import os
import random
import string
import sys
import time
import tracemalloc
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loguru import logger
from sync import _enrich_users
from clients import PortWebhookClient


FIRST_NAMES = ["James", "Mary", "John", "Patricia", "Robert", "Jennifer", "Michael",
               "Linda", "David", "Elizabeth", "William", "Barbara", "Richard", "Susan",
               "Joseph", "Jessica", "Thomas", "Sarah", "Charles", "Karen"]

LAST_NAMES = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
              "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez",
              "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin"]

DEPARTMENTS = ["Engineering", "Sales", "Marketing", "HR", "Finance", "Operations",
               "Legal", "Support", "Product", "Design"]

GROUP_NAMES = [
    "Network", "Hardware", "Software", "Database", "Security", "Cloud",
    "DevOps", "QA", "Frontend", "Backend", "Mobile", "Data Science",
    "Infrastructure", "Platform", "SRE", "Incident Response",
    "Change Management", "Service Desk", "Release Management", "Compliance",
]


def _random_id() -> str:
    return "".join(random.choices(string.hexdigits.lower(), k=32))


def _make_field(value: str) -> dict:
    return {"value": value, "display_value": value}


def generate_users(count: int) -> list[dict]:
    """Generate fake ServiceNow sys_user records."""
    users = []
    for _ in range(count):
        first = random.choice(FIRST_NAMES)
        last = random.choice(LAST_NAMES)
        sys_id = _random_id()
        users.append({
            "sys_id": _make_field(sys_id),
            "name": _make_field(f"{first} {last}"),
            "first_name": _make_field(first),
            "last_name": _make_field(last),
            "email": _make_field(f"{first.lower()}.{last.lower()}_{sys_id[:4]}@example.com"),
            "user_name": _make_field(f"{first.lower()}.{last.lower()}_{sys_id[:4]}"),
            "title": _make_field(random.choice(["Engineer", "Manager", "Director", "Analyst", "Specialist"])),
            "department": _make_field(random.choice(DEPARTMENTS)),
            "active": _make_field(random.choice(["true", "false"])),
            "company": _make_field("ACME Corp"),
            "location": _make_field("San Diego, CA"),
            "phone": _make_field(f"+1-555-{random.randint(1000,9999)}"),
            "vip": _make_field("false"),
            "sys_created_on": _make_field("2024-01-15 08:30:00"),
        })
    return users


def generate_memberships(users: list[dict], groups_per_user: int = 3) -> dict[str, list[dict]]:
    """Generate fake membership lookup."""
    lookup: dict[str, list[dict]] = {}
    for user in users:
        user_id = user["sys_id"]["value"]
        num_groups = random.randint(0, groups_per_user * 2)
        if num_groups > 0:
            groups = random.sample(GROUP_NAMES, min(num_groups, len(GROUP_NAMES)))
            lookup[user_id] = [
                {"value": _random_id(), "display_value": g} for g in groups
            ]
    return lookup


class MockWebhookHandler(BaseHTTPRequestHandler):
    """HTTP handler that simulates Port webhook with optional rate limiting."""

    rate_limit_pct = 0
    received_count = 0
    rejected_count = 0
    lock = threading.Lock()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(content_length)

        with self.lock:
            MockWebhookHandler.received_count += 1

            if random.randint(1, 100) <= self.rate_limit_pct:
                MockWebhookHandler.rejected_count += 1
                self.send_response(429)
                self.send_header("Retry-After", "1")
                self.end_headers()
                self.wfile.write(b'{"error": "rate limited"}')
                return

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, format, *args):
        pass


def start_mock_server(port: int, rate_limit_pct: int) -> HTTPServer:
    MockWebhookHandler.rate_limit_pct = rate_limit_pct
    MockWebhookHandler.received_count = 0
    MockWebhookHandler.rejected_count = 0
    server = HTTPServer(("127.0.0.1", port), MockWebhookHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


async def run_stress_test(args: argparse.Namespace) -> None:
    tracemalloc.start()

    logger.info(f"Generating {args.users} fake users...")
    t0 = time.monotonic()
    users = generate_users(args.users)
    gen_time = time.monotonic() - t0
    logger.info(f"Generated {len(users)} users in {gen_time:.2f}s")

    logger.info("Generating memberships...")
    memberships = generate_memberships(users, groups_per_user=args.groups_per_user)
    users_with_groups = len(memberships)
    total_memberships = sum(len(v) for v in memberships.values())
    logger.info(f"Generated {total_memberships} memberships for {users_with_groups} users")

    logger.info("Enriching users...")
    t0 = time.monotonic()
    _enrich_users(users, memberships)
    enrich_time = time.monotonic() - t0
    logger.info(f"Enrichment completed in {enrich_time:.4f}s")

    current, peak = tracemalloc.get_traced_memory()
    logger.info(f"Memory - current: {current / 1024 / 1024:.1f} MB, peak: {peak / 1024 / 1024:.1f} MB")

    if args.dry_run:
        logger.info("Dry run - skipping webhook send")
        tracemalloc.stop()
        return

    webhook_url = args.webhook_url
    mock_server = None

    if args.mock_server:
        port = args.mock_port
        mock_server = start_mock_server(port, args.rate_limit_pct)
        webhook_url = f"http://127.0.0.1:{port}/webhook"
        logger.info(
            f"Mock server started on {webhook_url} "
            f"(rate limit: {args.rate_limit_pct}%)"
        )

    if not webhook_url:
        logger.error("No webhook URL. Use --webhook-url or --mock-server")
        return

    logger.info(f"Sending {len(users)} records to {webhook_url}...")
    t0 = time.monotonic()

    PAGE_SIZE = 100
    total_ok = 0
    total_fail = 0
    async with PortWebhookClient(webhook_url) as port:
        for i in range(0, len(users), PAGE_SIZE):
            page = users[i:i + PAGE_SIZE]
            ok, fail = await port.send_records(page)
            total_ok += ok
            total_fail += fail
            logger.info(
                f"Page {i // PAGE_SIZE + 1}: {ok} ok, {fail} failed "
                f"({total_ok + total_fail}/{len(users)} total)"
            )
    ok, fail = total_ok, total_fail

    send_time = time.monotonic() - t0
    rps = len(users) / send_time if send_time > 0 else 0

    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    logger.info("=" * 60)
    logger.info(f"RESULTS")
    logger.info(f"  Users:          {args.users:,}")
    logger.info(f"  Memberships:    {total_memberships:,}")
    logger.info(f"  Succeeded:      {ok:,}")
    logger.info(f"  Failed:         {fail:,}")
    logger.info(f"  Send time:      {send_time:.2f}s")
    logger.info(f"  Throughput:     {rps:.1f} records/sec")
    logger.info(f"  Peak memory:    {peak / 1024 / 1024:.1f} MB")

    if mock_server:
        logger.info(f"  Mock received:  {MockWebhookHandler.received_count:,}")
        logger.info(f"  Mock 429s:      {MockWebhookHandler.rejected_count:,}")
        mock_server.shutdown()

    logger.info("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Stress test for ServiceNow user group sync")
    parser.add_argument("--users", type=int, default=10000, help="Number of fake users (default: 10000)")
    parser.add_argument("--groups-per-user", type=int, default=3, help="Avg groups per user (default: 3)")
    parser.add_argument("--webhook-url", help="Real webhook URL to test against")
    parser.add_argument("--mock-server", action="store_true", help="Run a local mock webhook server")
    parser.add_argument("--mock-port", type=int, default=9876, help="Mock server port (default: 9876)")
    parser.add_argument("--rate-limit-pct", type=int, default=10, help="Percentage of 429 responses from mock (default: 10)")
    parser.add_argument("--dry-run", action="store_true", help="Generate and enrich only, skip sending")
    args = parser.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="INFO")

    asyncio.run(run_stress_test(args))


if __name__ == "__main__":
    main()
