"""
Bombino SaaS Diagnostic & Data-Integrity Runner.

Usage:
    python diagnose.py            # Run offline checks + live DB invariant checks
    python diagnose.py --offline  # Run only offline static/contract checks
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def run_offline_checks() -> list[str]:
    """Verify app imports, OpenAPI schema, pool_pre_ping, and core routes without a DB."""
    failures: list[str] = []

    try:
        import database
        import main

        if not getattr(database.engine.pool, "_pre_ping", False):
            failures.append("database.engine does not have pool_pre_ping=True enabled.")

        schema = main.app.openapi()
        paths = set(schema.get("paths", {}).keys())
        required_paths = {
            "/health",
            "/api/v1/health",
            "/api/v1/state",
            "/api/v1/sync-token",
            "/api/v1/rolls/",
            "/api/v1/felts/",
            "/api/v1/orders/",
            "/api/v1/bills/",
            "/api/v1/clients/",
        }
        missing = sorted(p for p in required_paths if p not in paths)
        if missing:
            failures.append(f"Missing expected OpenAPI paths: {missing}")

        if not schema.get("paths"):
            failures.append("OpenAPI schema has no registered paths.")
    except Exception as exc:
        failures.append(f"Offline import/OpenAPI check failed: {exc!r}")

    return failures


async def run_db_invariant_checks() -> list[str]:
    """Run read-only PostgreSQL data-integrity checks against the configured database."""
    from sqlalchemy import text
    from database import AsyncSessionLocal

    checks: list[tuple[str, str]] = [
        (
            "Active rolls with non-positive dimensions (x <= 0 or y <= 0)",
            "SELECT COUNT(*) FROM rolls WHERE is_deleted = false AND (x <= 0 OR y <= 0)",
        ),
        (
            "Active felts with negative units (units < 0)",
            "SELECT COUNT(*) FROM felts WHERE is_deleted = false AND units < 0",
        ),
        (
            "Orders with negative total_price",
            "SELECT COUNT(*) FROM orders WHERE total_price < 0",
        ),
        (
            "Bills with negative total_price",
            "SELECT COUNT(*) FROM bills WHERE total_price < 0",
        ),
        (
            "Quotations with negative total_price",
            "SELECT COUNT(*) FROM quotations WHERE total_price < 0",
        ),
        (
            "Duplicate active roll codes",
            "SELECT COUNT(*) FROM (SELECT code FROM rolls WHERE is_deleted = false GROUP BY code HAVING COUNT(*) > 1) d",
        ),
        (
            "Duplicate active felt codes",
            "SELECT COUNT(*) FROM (SELECT code FROM felts WHERE is_deleted = false GROUP BY code HAVING COUNT(*) > 1) d",
        ),
        (
            "Reversed orders that still have linked bills",
            "SELECT COUNT(*) FROM bills b JOIN orders o ON b.order_id = o.id WHERE o.reversed = true",
        ),
        (
            "Bills pointing to missing orders",
            "SELECT COUNT(*) FROM bills b LEFT JOIN orders o ON b.order_id = o.id WHERE b.order_id IS NOT NULL AND o.id IS NULL",
        ),
        (
            "Active orders pointing to deleted rolls",
            "SELECT COUNT(*) FROM orders o JOIN rolls r ON o.roll_id = r.id WHERE o.reversed = false AND r.is_deleted = true",
        ),
    ]

    failures: list[str] = []
    async with AsyncSessionLocal() as session:
        try:
            await session.execute(text("SELECT 1"))
        except Exception as exc:
            return [f"Database connectivity check failed: {exc!r}"]

        for label, sql in checks:
            try:
                count = (await session.execute(text(sql))).scalar_one()
                if count and int(count) > 0:
                    failures.append(f"{label}: {count} row(s) found")
            except Exception as exc:
                failures.append(f"Invariant query failed ({label}): {exc!r}")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Bombino SaaS Diagnostic Runner")
    parser.add_argument("--offline", action="store_true", help="Skip live database invariant checks")
    args = parser.parse_args()

    print("== Bombino Diagnostic: Offline Contract Checks ==")
    offline_failures = run_offline_checks()
    if offline_failures:
        for item in offline_failures:
            print(f"[FAIL] {item}")
    else:
        print("[PASS] App imports, pool_pre_ping, and OpenAPI contract look healthy.")

    db_failures: list[str] = []
    if not args.offline:
        print("\n== Bombino Diagnostic: Live DB Invariant Checks ==")
        db_failures = asyncio.run(run_db_invariant_checks())
        if db_failures:
            for item in db_failures:
                print(f"[FAIL] {item}")
        else:
            print("[PASS] Database connectivity and all data-integrity invariants passed.")

    total_failures = len(offline_failures) + len(db_failures)
    print(f"\nSummary: {total_failures} issue(s) found.")
    return 1 if total_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
