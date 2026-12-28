import asyncio
import json
from typing import ClassVar

import pytest
import yaml
from httpx2 import ASGITransport, AsyncClient

from app import main
from tests.conftest import REPO_PROFILES


def call(method, path, json=None):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, json=json)

    return asyncio.run(request())


REPO_COPYWRITER = (REPO_PROFILES / "copywriter.yaml").read_text()


def new_agent(**fields):
    return {
        "id": "researcher",
        "name": "Researcher",
        "role": "Collects facts for a brief.",
        "description": "Finds sources.",
        "instructions": "Cite every source.",
        "provider": "ollama",
        "model": "qwen2.5:7b",
        "skills": ["copywriting"],
        "tools": ["text_stats"],
        "permissions": {"analyze_text": True},
        "limits": {"max_retries": 1, "timeout_seconds": 30},
        **fields,
    }


def test_creates_an_agent_and_reloads_the_catalog(profiles_dir):
    response = call("POST", "/agent-profiles", new_agent(version=7))

    assert response.status_code == 201
    created = response.json()
    assert created == new_agent(status="active", version=1)
    saved = yaml.safe_load((profiles_dir / "researcher.yaml").read_text())
    assert saved == created
    assert call("GET", "/agent-profiles/researcher").json() == created
    listed = [profile["id"] for profile in call("GET", "/agent-profiles").json()]
    assert listed == ["copywriter", "researcher", "reviewer", "video-producer"]


def test_refuses_to_create_an_existing_agent(profiles_dir):
    before = (profiles_dir / "copywriter.yaml").read_bytes()

    response = call("POST", "/agent-profiles", new_agent(id="copywriter"))

    assert response.status_code == 409
    assert response.json() == {"detail": "Agent already exists."}
    assert (profiles_dir / "copywriter.yaml").read_bytes() == before


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"skills": ["ghost"]}, "Invalid agent: unknown skill 'ghost'."),
        ({"tools": ["shell"]}, "Invalid agent: unknown tool 'shell'."),
        ({"permissions": {"root": True}}, "Invalid agent: unknown permission 'root'."),
        ({"skills": ["copywriting", "copywriting"]}, "Invalid agent: repeated skill."),
    ],
)
def test_rejects_unknown_assignments_without_writing(profiles_dir, fields, message):
    created = call("POST", "/agent-profiles", new_agent(**fields))
    updated = call("PUT", "/agent-profiles/copywriter", copywriter_edit(**fields))

    assert created.status_code == 422
    assert created.json() == {"detail": message}
    assert not (profiles_dir / "researcher.yaml").exists()
    assert updated.status_code == 422
    assert updated.json() == {"detail": message}
    assert (profiles_dir / "copywriter.yaml").read_text() == REPO_COPYWRITER
    assert not (profiles_dir / "history").exists()


@pytest.mark.parametrize(
    "fields",
    [
        {"id": "Bad_Id"},
        {"provider": "openai"},
        {"model": "../../etc/passwd"},
        {"model": "a b"},
        {"limits": {"max_retries": 9, "timeout_seconds": 30}},
        {"limits": {"max_retries": 0, "timeout_seconds": 0}},
        {"status": "paused"},
        {"shell": True},
    ],
)
def test_rejects_invalid_profile_fields(profiles_dir, fields):
    response = call("POST", "/agent-profiles", new_agent(**fields))

    assert response.status_code == 422
    assert sorted(path.name for path in profiles_dir.iterdir()) == [
        "copywriter.yaml",
        "reviewer.yaml",
        "video-producer.yaml",
    ]


def copywriter_edit(**fields):
    return {
        "id": "copywriter",
        "name": "Copywriter",
        "role": "Writes marketing drafts from a brief.",
        "skills": ["copywriting"],
        "tools": ["text_stats"],
        "permissions": {"analyze_text": True},
        "version": 1,
        **fields,
    }


def test_each_save_archives_the_previous_version(profiles_dir):
    first = call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))
    second = call(
        "PUT", "/agent-profiles/copywriter", copywriter_edit(model="m2", version=2)
    )

    assert first.status_code == 200
    assert first.json()["version"] == 2
    assert second.json()["version"] == 3
    assert second.json()["model"] == "m2"
    history = profiles_dir / "history" / "copywriter"
    assert (history / "v1.yaml").read_text() == REPO_COPYWRITER
    assert yaml.safe_load((history / "v2.yaml").read_text())["model"] == "m1"
    versions = call("GET", "/agent-profiles/copywriter/versions").json()
    assert [(v["version"], v["model"]) for v in versions] == [(1, None), (2, "m1")]
    assert call("GET", "/agent-profiles/copywriter").json()["version"] == 3
    profiles = {p["id"]: p for p in call("GET", "/agent-profiles").json()}
    assert profiles["copywriter"]["model"] == "m2"


def test_refuses_a_save_based_on_an_old_version(profiles_dir):
    call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    stale = call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m9"))

    assert stale.status_code == 409
    assert stale.json() == {
        "detail": "The agent changed since it was loaded. Reload it."
    }
    assert call("GET", "/agent-profiles/copywriter").json()["model"] == "m1"


def test_the_agent_id_cannot_change(profiles_dir):
    response = call("PUT", "/agent-profiles/copywriter", copywriter_edit(id="reviewer"))

    assert response.status_code == 422
    assert response.json() == {"detail": "The agent id cannot change."}
    assert (profiles_dir / "copywriter.yaml").read_text() == REPO_COPYWRITER


def test_an_agent_a_workflow_uses_cannot_be_disabled(profiles_dir):
    response = call(
        "PUT", "/agent-profiles/copywriter", copywriter_edit(status="disabled")
    )
    call("POST", "/agent-profiles", new_agent())
    unused = call(
        "PUT",
        "/agent-profiles/researcher",
        new_agent(status="disabled", version=1),
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "This agent is used by a workflow and cannot be disabled."
    }
    assert (profiles_dir / "copywriter.yaml").read_text() == REPO_COPYWRITER
    assert unused.status_code == 200
    assert unused.json()["status"] == "disabled"


def test_lists_the_agents_each_workflow_uses():
    response = call("GET", "/workflow-agents")

    assert response.json() == {
        "copy-review": ["copywriter", "reviewer"],
        "create-reel": ["video-producer"],
    }


def test_duplicates_an_agent_with_a_new_id(profiles_dir):
    call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    copy = call("POST", "/agent-profiles/copywriter/duplicate", {"id": "copy-two"})
    named = call(
        "POST",
        "/agent-profiles/copywriter/duplicate",
        {"id": "copy-three", "name": "Short copy"},
    )

    assert copy.status_code == 201
    assert copy.json() == copywriter_edit(
        id="copy-two",
        name="Copywriter (copy)",
        model="m1",
        description="",
        instructions="",
        provider="simulated",
        limits={"max_retries": 0, "timeout_seconds": 90},
        status="active",
    )
    assert named.json()["name"] == "Short copy"
    assert (profiles_dir / "copy-two.yaml").is_file()
    assert not (profiles_dir / "history" / "copy-two").exists()


def test_duplicate_refuses_existing_or_unknown_agents(profiles_dir):
    existing = call("POST", "/agent-profiles/copywriter/duplicate", {"id": "reviewer"})
    unknown = call("POST", "/agent-profiles/ghost/duplicate", {"id": "other"})

    assert existing.status_code == 409
    assert (profiles_dir / "reviewer.yaml").read_text() == (
        REPO_PROFILES / "reviewer.yaml"
    ).read_text()
    assert unknown.status_code == 404
    assert not (profiles_dir / "other.yaml").exists()


@pytest.mark.parametrize(
    "path",
    [
        "/agent-profiles/ghost",
        "/agent-profiles/Copywriter",
        "/agent-profiles/..%2Fsecrets",
        "/agent-profiles/ghost/versions",
    ],
)
def test_unknown_agents_are_not_found(path):
    response = call("GET", path)

    assert response.status_code == 404


def test_refuses_symlinked_profile_files(profiles_dir, tmp_path):
    outside = tmp_path / "outside.yaml"
    outside.write_text("kept")
    (profiles_dir / "researcher.yaml").symlink_to(outside)
    copywriter = profiles_dir / "copywriter.yaml"
    target = tmp_path / "copywriter.yaml"
    copywriter.rename(target)
    copywriter.symlink_to(target)

    created = call("POST", "/agent-profiles", new_agent())
    updated = call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    # The catalog refuses symlinked profiles, so nothing is written.
    assert created.status_code == 500
    assert created.json() == {"detail": "The agent profile files could not be used."}
    assert outside.read_text() == "kept"
    assert updated.status_code == 500
    assert target.read_text() == REPO_COPYWRITER


def test_refuses_a_symlinked_history_folder(profiles_dir, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (profiles_dir / "history").symlink_to(outside)

    response = call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    assert response.status_code == 500
    assert list(outside.iterdir()) == []
    assert (profiles_dir / "copywriter.yaml").read_text() == REPO_COPYWRITER


class FakeOllama:
    """Record Ollama requests instead of sending them."""

    calls: ClassVar[list[dict]] = []

    def __init__(self, host, port, *, timeout):
        self.call = {"host": host, "port": port, "timeout": timeout}

    def request(self, _method, _path, *, body, headers):
        self.call.update(json.loads(body))
        FakeOllama.calls.append(self.call)

    def getresponse(self):
        return self

    status = 200

    def read(self):
        return json.dumps({"response": f"Output {len(FakeOllama.calls)}"}).encode()

    def close(self):
        pass


@pytest.fixture
def fake_ollama(monkeypatch):
    FakeOllama.calls = []
    monkeypatch.setattr("http.client.HTTPConnection", FakeOllama)
    return FakeOllama.calls


def run_copy_review():
    return call("POST", "/workflows/copy-review/runs", {"brief": "Write a coffee ad."})


def test_copy_review_uses_each_profile_provider_and_model(monkeypatch, fake_ollama):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    edit = copywriter_edit(
        provider="ollama",
        model="qwen2.5:7b",
        instructions="Use short sentences.",
        limits={"max_retries": 0, "timeout_seconds": 12},
    )
    assert call("PUT", "/agent-profiles/copywriter", edit).status_code == 200

    run = run_copy_review().json()

    assert run["status"] == "completed"
    assert run["provider"] == "mixed"
    assert len(fake_ollama) == 1
    request = fake_ollama[0]
    assert (request["host"], request["port"]) == ("127.0.0.1", 11434)
    assert request["model"] == "qwen2.5:7b"
    assert request["timeout"] == 12
    assert "Use short sentences." in request["system"]
    assert "## Skill: copywriting" in request["system"]
    assert [step["output"] for step in run["steps"]] == [
        "Output 1",
        "Sample review (not AI-generated).",
    ]


def test_the_next_run_uses_a_changed_model(monkeypatch, fake_ollama):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    run_copy_review()
    call("PUT", "/agent-profiles/reviewer", reviewer_edit(model="mistral:7b"))
    run_copy_review()

    assert [request["model"] for request in fake_ollama] == [
        "llama3.2:3b",
        "llama3.2:3b",
        "llama3.2:3b",
        "mistral:7b",
    ]
    assert all(request["timeout"] == 90 for request in fake_ollama)


def reviewer_edit(**fields):
    return {
        "id": "reviewer",
        "name": "Reviewer",
        "role": "Reviews drafts against their brief.",
        "skills": ["copy-review"],
        "version": 1,
        **fields,
    }


def test_a_save_that_failed_after_archiving_can_be_retried(profiles_dir, monkeypatch):
    def fail(*_args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(main.agent_admin.os, "replace", fail)
        with pytest.raises(OSError):
            call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))
    retried = call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    assert retried.status_code == 200
    assert retried.json()["version"] == 2
    history = profiles_dir / "history" / "copywriter"
    assert (history / "v1.yaml").read_text() == REPO_COPYWRITER


def test_saved_files_are_readable_like_the_originals(profiles_dir):
    call("POST", "/agent-profiles", new_agent())
    call("PUT", "/agent-profiles/copywriter", copywriter_edit(model="m1"))

    for path in (
        profiles_dir / "researcher.yaml",
        profiles_dir / "copywriter.yaml",
        profiles_dir / "history" / "copywriter" / "v1.yaml",
    ):
        assert path.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("field", ["name", "role"])
def test_rejects_overlong_names_and_roles(profiles_dir, field):
    response = call("POST", "/agent-profiles", new_agent(**{field: "x" * 501}))

    assert response.status_code == 422
    assert not (profiles_dir / "researcher.yaml").exists()
