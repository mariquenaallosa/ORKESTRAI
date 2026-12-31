"""Measure run listings, event reads and event streams on a large database.

Usage, from backend/:
    uv run --locked python -m scripts.benchmark [--runs 10000] [--repeat 15]

The database is a throwaway file in a temporary folder; nothing in data/ is
read or written. Results are medians in milliseconds.
"""

import argparse
import asyncio
import gzip
import random
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import insert, text

from app import main, storage
from app.database import dispose_engines
from app.models import workflow_events, workflow_runs
from app.serve import FRONTEND_DIST

WORKFLOWS = (("copy-review", None), ("create-reel", "aldisco"), ("launch-plan", None))
STATUSES = ("completed", "completed", "completed", "failed", "cancelled")
EVENTS_PER_RUN = 12
STEPS = [
    {"agent": "copywriter", "status": "completed", "output": "Draft " * 40},
    {"agent": "reviewer", "status": "completed", "output": "Review " * 40},
]


def seed(runs: int) -> UUID:
    """Fill the database and return a finished copy-review run to read."""
    started = datetime(2026, 1, 1, tzinfo=UTC)
    rows, events = [], []
    sample = None
    for number in range(runs):
        workflow_id, client_id = WORKFLOWS[number % len(WORKFLOWS)]
        run_id = uuid4()
        status = random.choice(STATUSES)
        if sample is None and workflow_id == "copy-review" and status == "completed":
            sample = run_id
        created = started + timedelta(minutes=number)
        rows.append(
            {
                "run_id": str(run_id),
                "workflow_id": workflow_id,
                "client_id": client_id,
                "brief": f"Brief {number}",
                "status": status,
                "provider": "simulated",
                "steps": STEPS,
                "created_at": created,
                "finished_at": created + timedelta(seconds=30),
            }
        )
        for sequence in range(1, EVENTS_PER_RUN + 1):
            events.append(
                {
                    "run_id": str(run_id),
                    "sequence": sequence,
                    "step": "copywriter" if sequence < 7 else "reviewer",
                    "status": "completed" if sequence % 2 == 0 else "started",
                    "timestamp": (created + timedelta(seconds=sequence)).isoformat(),
                }
            )
    with main.database().begin() as connection:
        connection.execute(insert(workflow_runs), rows)
        connection.execute(insert(workflow_events), events)
    assert sample is not None
    return sample


def median_ms(samples: list[float]) -> float:
    return statistics.median(samples) * 1000


async def measure(repeat: int, run_id: UUID) -> dict[str, float]:
    base = "/workflows/copy-review/runs"
    paths = {
        "list copy-review runs": base,
        "run detail": f"{base}/{run_id}",
        "run events": f"{base}/{run_id}/events",
        "event stream (finished run)": f"{base}/{run_id}/events/stream",
    }
    results = {}
    async with AsyncClient(
        transport=ASGITransport(app=main.app), base_url="http://bench"
    ) as client:
        for name, path in paths.items():
            samples = []
            for _ in range(repeat):
                start = time.perf_counter()
                response = await client.get(path)
                response.raise_for_status()
                samples.append(time.perf_counter() - start)
            results[name] = median_ms(samples)
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        storage.list_finished_runs(main.database(), "create-reel", "aldisco")
        samples.append(time.perf_counter() - start)
    results["list create-reel runs of a client (storage)"] = median_ms(samples)
    return results


def query_plans() -> list[str]:
    plans = []
    with main.database().connect() as connection:
        for client_filter in ("", " AND client_id = 'aldisco'"):
            rows = connection.execute(
                text(
                    "EXPLAIN QUERY PLAN SELECT run_id, status FROM workflow_runs "
                    "WHERE status IN ('completed', 'failed') "
                    f"AND workflow_id = 'create-reel'{client_filter} ORDER BY run_id"
                )
            )
            plans.append(" | ".join(row.detail for row in rows))
    return plans


def asset_sizes() -> list[tuple[str, int, int]]:
    assets = FRONTEND_DIST / "assets"
    if not assets.is_dir():
        return []
    return [
        (path.name, path.stat().st_size, len(gzip.compress(path.read_bytes(), 6)))
        for path in sorted(assets.iterdir())
        if path.suffix in {".js", ".css"}
    ]


def main_command(runs: int, repeat: int) -> None:
    random.seed(14)
    with tempfile.TemporaryDirectory() as scratch:
        main.DATABASE_PATH = Path(scratch) / "orkestrai.db"
        try:
            start = time.perf_counter()
            run_id = seed(runs)
            print(
                f"Seeded {runs} runs and {runs * EVENTS_PER_RUN} events in "
                f"{time.perf_counter() - start:.1f} s.\n"
            )
            for name, value in asyncio.run(measure(repeat, run_id)).items():
                print(f"{name:<45} {value:8.2f} ms")
            print("\nQuery plans for a workflow's finished runs:")
            for plan in query_plans():
                print(f"  {plan}")
        finally:
            dispose_engines()
    sizes = asset_sizes()
    if sizes:
        print("\nFrontend assets (raw / gzip):")
        for name, raw, packed in sizes:
            print(f"  {name:<40} {raw / 1024:8.1f} KB {packed / 1024:8.1f} KB")
    else:
        print(f"\nNo frontend build in {FRONTEND_DIST}; asset sizes skipped.")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m scripts.benchmark")
    parser.add_argument("--runs", type=int, default=10000)
    parser.add_argument("--repeat", type=int, default=15)
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_arguments()
    main_command(arguments.runs, arguments.repeat)
