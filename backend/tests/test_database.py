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
from app.workflow import WorkflowStep, WorkflowStepEvent

RUNS = "/workflows/copy-review/runs"


def test_migrations_create_the_schema_the_models_describe():
    with main.database().connect() as connection:
        context = MigrationContext.configure(connection)
        assert context.get_current_revision() == "0008"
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
    assert len(before[2]) == 5


def test_upgrading_a_0001_database_keeps_its_runs_and_events(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine, get_engine

    path = tmp_path / "old.db"
    old_engine = create_database_engine(path)
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with old_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                "provider, steps, created_at, finished_at) VALUES ('0b0e9f3a-1111-4222-8333-944455556666', "
                "'copy-review', 'Brief', 'completed', 'simulated', "
                """'[{"agent": "copywriter", "status": "completed", "output": "D"}]', """
                "'2026-12-24 10:00:00', '2026-12-24 10:00:01')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO workflow_events (run_id, sequence, step, status, "
                "timestamp, reason) VALUES ('0b0e9f3a-1111-4222-8333-944455556666', 1, 'copywriter', 'started', "
                "'2026-12-24T10:00:00+00:00', NULL)"
            )
        )
    old_engine.dispose()

    engine = get_engine(path)

    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert context.get_current_revision() == "0008"
        assert compare_metadata(context, metadata) == []
    run = storage.get_run(engine, "0b0e9f3a-1111-4222-8333-944455556666")
    assert run.status == "completed"
    assert [WorkflowStep.model_validate(step).model_dump() for step in run.steps] == [
        {
            "agent": "copywriter",
            "status": "completed",
            "output": "D",
            "skills": [],
            "tools": [],
        }
    ]
    [(sequence, event)] = storage.events_after(
        engine, "0b0e9f3a-1111-4222-8333-944455556666"
    )
    assert sequence == 1
    assert (event.step, event.status, event.skills, event.tool) == (
        "copywriter",
        "started",
        None,
        None,
    )


def test_client_migration_keeps_runs_and_events_both_ways(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine

    run_id = "0b0e9f3a-1111-4222-8333-944455556666"
    engine = create_database_engine(tmp_path / "client.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))

    def counts(connection):
        return tuple(
            connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            for table in ("workflow_runs", "workflow_events")
        )

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0003")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                f"created_at) VALUES ('{run_id}', 'copy-review', 'Brief', "
                "'completed', '2026-12-24 10:00:00')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO workflow_events (run_id, sequence, step, status, "
                f"timestamp) VALUES ('{run_id}', 1, 'copywriter', 'started', "
                "'2026-12-24T10:00:00+00:00')"
            )
        )

        command.upgrade(config, "0004")
        assert counts(connection) == (1, 1)
        assert (
            connection.execute(text("SELECT client_id FROM workflow_runs")).scalar()
            is None
        )

        command.downgrade(config, "0003")
        assert counts(connection) == (1, 1)
        columns = [
            row[1]
            for row in connection.execute(text("PRAGMA table_info(workflow_runs)"))
        ]
        assert "client_id" not in columns
    engine.dispose()


def test_workflow_version_migration_keeps_runs_and_events_both_ways(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine

    run_id = "0b0e9f3a-1111-4222-8333-944455557777"
    engine = create_database_engine(tmp_path / "version.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))

    def counts(connection):
        return tuple(
            connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            for table in ("workflow_runs", "workflow_events")
        )

    def columns(connection):
        return [
            row[1]
            for row in connection.execute(text("PRAGMA table_info(workflow_runs)"))
        ]

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0004")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                f"created_at) VALUES ('{run_id}', 'copy-review', 'Brief', "
                "'completed', '2026-12-24 10:00:00')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO workflow_events (run_id, sequence, step, status, "
                f"timestamp) VALUES ('{run_id}', 1, 'copywriter', 'started', "
                "'2026-12-24T10:00:00+00:00')"
            )
        )

        command.upgrade(config, "0005")
        assert counts(connection) == (1, 1)
        assert "workflow_version" in columns(connection)
        assert (
            connection.execute(
                text("SELECT workflow_version FROM workflow_runs")
            ).scalar()
            is None
        )

        command.downgrade(config, "0004")
        assert counts(connection) == (1, 1)
        assert "workflow_version" not in columns(connection)
    engine.dispose()


def test_social_migration_adds_and_removes_its_tables_without_touching_runs(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine

    run_id = "0b0e9f3a-1111-4222-8333-944455558888"
    engine = create_database_engine(tmp_path / "social.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))

    def tables(connection):
        return {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            )
        }

    def counts(connection):
        return tuple(
            connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            for table in ("workflow_runs", "workflow_events")
        )

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0005")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                f"created_at) VALUES ('{run_id}', 'copy-review', 'Brief', "
                "'completed', '2026-12-24 10:00:00')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO workflow_events (run_id, sequence, step, status, "
                f"timestamp) VALUES ('{run_id}', 1, 'copywriter', 'started', "
                "'2026-12-24T10:00:00+00:00')"
            )
        )

        command.upgrade(config, "0006")
        assert {"social_posts", "social_post_events"} <= tables(connection)
        assert counts(connection) == (1, 1)

        command.downgrade(config, "0005")
        assert not {"social_posts", "social_post_events"} & tables(connection)
        assert counts(connection) == (1, 1)
    engine.dispose()


def test_interrupted_status_migration_keeps_runs_and_events_both_ways(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine

    running = "0b0e9f3a-1111-4222-8333-944455559999"
    finished = "0b0e9f3a-1111-4222-8333-94445555aaaa"
    engine = create_database_engine(tmp_path / "checkpoints.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))

    def rows(connection, table):
        return connection.execute(
            text(f"SELECT * FROM {table} ORDER BY 1, 2")
        ).fetchall()

    def tables(connection):
        return {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            )
        }

    def set_status(connection, status):
        connection.execute(
            text(f"UPDATE workflow_runs SET status = '{status}' WHERE run_id = :id"),
            {"id": running},
        )

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0006")
        for run_id, status in ((running, "running"), (finished, "completed")):
            connection.execute(
                text(
                    "INSERT INTO workflow_runs (run_id, workflow_id, client_id, "
                    "workflow_version, brief, status, provider, steps, created_at) "
                    f"VALUES ('{run_id}', 'launch', 'aldisco', 3, 'Brief', "
                    f"'{status}', 'simulated', "
                    """'[{"agent": "draft", "status": "completed", "output": "D"}]', """
                    "'2026-12-24 10:00:00')"
                )
            )
            for sequence in (1, 2):
                connection.execute(
                    text(
                        "INSERT INTO workflow_events (run_id, sequence, step, "
                        "status, timestamp, reason, skills, tool, progress) "
                        f"VALUES ('{run_id}', {sequence}, 'draft', 'progress', "
                        "'2026-12-24T10:00:00+00:00', NULL, '[\"copywriting\"]', "
                        "'text_stats', 0.5)"
                    )
                )
        runs_before = rows(connection, "workflow_runs")
        events_before = rows(connection, "workflow_events")

        command.upgrade(config, "0007")
        assert rows(connection, "workflow_runs") == runs_before
        assert rows(connection, "workflow_events") == events_before
        assert "run_checkpoints" in tables(connection)
        assert connection.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        set_status(connection, "interrupted")
        with pytest.raises(IntegrityError), connection.begin_nested():
            set_status(connection, "paused")
        connection.execute(
            text(
                "INSERT INTO run_checkpoints (run_id, task_id, step, saved_at) "
                f"VALUES ('{running}', 'draft', '{{}}', '2026-12-24 10:00:01')"
            )
        )

        command.downgrade(config, "0006")
        assert "run_checkpoints" not in tables(connection)
        assert rows(connection, "workflow_events") == events_before
        statuses = dict(
            connection.execute(text("SELECT run_id, status FROM workflow_runs")).all()
        )
        assert statuses == {running: "failed", finished: "completed"}
        assert connection.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        with pytest.raises(IntegrityError), connection.begin_nested():
            set_status(connection, "interrupted")
    engine.dispose()


def test_a_failed_0007_upgrade_can_be_retried(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine, migrate

    run_id = "0b0e9f3a-1111-4222-8333-94445555bbbb"
    engine = create_database_engine(tmp_path / "retry.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0006")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                f"created_at) VALUES ('{run_id}', 'copy-review', 'Brief', "
                "'completed', '2026-12-24 10:00:00')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO workflow_events (run_id, sequence, step, status, "
                f"timestamp) VALUES ('{run_id}', 1, 'copywriter', 'started', "
                "'2026-12-24T10:00:00+00:00')"
            )
        )
        # Makes restoring the events fail, as a full disk would.
        connection.execute(
            text(
                "CREATE TRIGGER block_restore BEFORE INSERT ON workflow_events "
                "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
            )
        )

    with pytest.raises(Exception, match="disk full"):
        migrate(engine)
    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER block_restore"))

    migrate(engine)

    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert context.get_current_revision() == "0008"
        assert (
            connection.execute(text("SELECT count(*) FROM workflow_events")).scalar()
            == 1
        )
        leftovers = connection.execute(
            text("SELECT name FROM sqlite_master WHERE name LIKE '_workflow_events%'")
        ).all()
        assert leftovers == []
    engine.dispose()


def test_run_listing_index_migration_both_ways(tmp_path):
    from alembic import command
    from alembic.config import Config

    from app.database import ALEMBIC_DIR, create_database_engine

    engine = create_database_engine(tmp_path / "index.db")
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))

    def indexes(connection):
        return {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'index'")
            )
        }

    def plan(connection):
        return " ".join(
            row[3]
            for row in connection.execute(
                text(
                    "EXPLAIN QUERY PLAN SELECT run_id FROM workflow_runs "
                    "WHERE workflow_id = 'copy-review' ORDER BY run_id"
                )
            )
        )

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0007")
        connection.execute(
            text(
                "INSERT INTO workflow_runs (run_id, workflow_id, brief, status, "
                "created_at) VALUES ('0b0e9f3a-1111-4222-8333-944455558888', "
                "'copy-review', 'Brief', 'completed', '2026-12-24 10:00:00')"
            )
        )

        command.upgrade(config, "0008")
        assert "ix_workflow_runs_workflow_id_run_id" in indexes(connection)
        assert "INDEX ix_workflow_runs_workflow_id_run_id" in plan(connection)

        command.downgrade(config, "0007")
        assert "ix_workflow_runs_workflow_id_run_id" not in indexes(connection)
        assert (
            connection.execute(text("SELECT count(*) FROM workflow_runs")).scalar() == 1
        )
    engine.dispose()
