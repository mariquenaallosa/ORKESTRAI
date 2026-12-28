import pytest
from sqlalchemy import select

from app import catalog, main, storage, tools
from app.database import dispose_engines
from app.models import workflow_events, workflow_runs


@pytest.fixture(autouse=True)
def database(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("database") / "orkestrai.db"
    monkeypatch.setattr(main, "DATABASE_PATH", path)
    yield path
    dispose_engines()


@pytest.fixture(autouse=True)
def productions(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("productions")
    monkeypatch.setattr(tools, "PRODUCTIONS_DIR", path)
    return path


@pytest.fixture(autouse=True)
def fresh_catalog():
    catalog.clear_catalog()
    yield
    catalog.clear_catalog()


def saved_run(run_id):
    return storage.get_run(main.database(), run_id)


def saved_events(run_id):
    return [
        event.model_dump(mode="json", exclude_none=True)
        for _, event in storage.events_after(main.database(), run_id)
    ]


def all_saved_events():
    with main.database().connect() as connection:
        return list(
            connection.execute(
                select(workflow_events.c.step, workflow_events.c.status).order_by(
                    workflow_events.c.run_id, workflow_events.c.sequence
                )
            )
        )


def all_saved_run_ids():
    with main.database().connect() as connection:
        return list(
            connection.execute(
                select(workflow_runs.c.run_id).order_by(workflow_runs.c.run_id)
            ).scalars()
        )
