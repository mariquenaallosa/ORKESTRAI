import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import main, storage
from app.database import dispose_engines
from app.models import metadata
from app.workflow import WorkflowStepEvent

RUNS = "/workflows/copy-review/runs"


def test_migrations_create_the_schema_the_models_describe():
    with main.database().connect() as connection:
        context = MigrationContext.configure(connection)
        assert context.get_current_revision() == "0001"
        assert compare_metadata(context, metadata) == []


def test_connections_enforce_foreign_keys_and_use_wal():
    engine = main.database()
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"

    orphan = WorkflowStepEvent(
        run_id=uuid4(), step="copywriter", status="started", timestamp=datetime.now(UTC)
    )
    with pytest.raises(IntegrityError):
        storage.record_event(engine, orphan)


def test_saved_runs_and_events_survive_a_restart(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)

    async def read(client, run_id):
        return (
            (await client.get(RUNS)).json(),
            (await client.get(f"{RUNS}/{run_id}")).json(),
            (await client.get(f"{RUNS}/{run_id}/events")).json(),
        )

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            created = await client.post(RUNS, json={"brief": "Write a coffee ad."})
            assert created.status_code == 201
            run_id = created.json()["run_id"]
            before = await read(client, run_id)

            # A new engine on the same file behaves like a restarted server.
            dispose_engines()
            after = await read(client, run_id)
            return created.json(), before, after

    run, before, after = asyncio.run(exercise())
    assert after == before
    assert before[1] == run
    assert len(before[2]) == 4
