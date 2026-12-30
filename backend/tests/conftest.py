import shutil

import pytest
from sqlalchemy import select

from app import catalog, clients, main, storage, teams, tools, workflow_defs
from app.database import dispose_engines
from app.models import workflow_events, workflow_runs

REPO_CLIENTS = clients.CLIENTS_DIR
REPO_PROFILES = catalog.PROFILES_DIR


@pytest.fixture(autouse=True)
def default_provider_urls(monkeypatch):
    """Ignore provider URLs set in the developer's environment."""
    monkeypatch.delenv("ORKESTRAI_OLLAMA_URL", raising=False)
    monkeypatch.delenv("ORKESTRAI_OPENAI_COMPATIBLE_URL", raising=False)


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
def profiles_dir(tmp_path_factory, monkeypatch):
    """A copy of the repository profiles, so tests never write to config/agents."""
    path = tmp_path_factory.mktemp("profiles") / "agents"
    path.mkdir()
    for profile in REPO_PROFILES.glob("*.yaml"):
        shutil.copyfile(profile, path / profile.name)
    monkeypatch.setattr(catalog, "PROFILES_DIR", path)
    return path


@pytest.fixture(autouse=True)
def teams_dir(tmp_path_factory, monkeypatch):
    """An empty teams folder, so tests never write to config/teams."""
    path = tmp_path_factory.mktemp("teams") / "teams"
    monkeypatch.setattr(teams, "TEAMS_DIR", path)
    return path


@pytest.fixture(autouse=True)
def workflows_dir(tmp_path_factory, monkeypatch):
    """An empty workflows folder, so tests never write to config/workflows."""
    path = tmp_path_factory.mktemp("workflows") / "workflows"
    monkeypatch.setattr(workflow_defs, "WORKFLOWS_DIR", path)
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


@pytest.fixture(autouse=True)
def clients_dir(tmp_path_factory, monkeypatch):
    """A copy of the repository clients, so tests never write to clients/."""
    path = tmp_path_factory.mktemp("clients")
    for profile in REPO_CLIENTS.glob("*/client.yaml"):
        folder = path / profile.parent.name
        folder.mkdir()
        for name in (clients.PROFILE_FILE, clients.BRAND_FILE):
            shutil.copyfile(profile.parent / name, folder / name)
    monkeypatch.setattr(clients, "CLIENTS_DIR", path)
    return path
