import asyncio
import json
from typing import ClassVar

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main
from app.providers import Completion
from tests.conftest import saved_events, saved_run


def call(method, path, json=None, headers=None):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, json=json, headers=headers)

    return asyncio.run(request())


def node(node_id, agent="copywriter"):
    return {"id": node_id, "agent": agent}


def graph(**fields):
    return {
        "id": "launch",
        "name": "Launch copy",
        "nodes": [node("draft"), node("review", "reviewer"), node("polish")],
        "edges": [
            {"source": "draft", "target": "review"},
            {"source": "review", "target": "polish"},
        ],
        **fields,
    }


def start(workflow_id="launch", brief="Write a coffee ad."):
    return call("POST", f"/workflows/{workflow_id}/runs/background", {"brief": brief})


@pytest.fixture(autouse=True)
def simulated(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)


def test_runs_a_saved_graph_with_the_simulated_provider():
    call("POST", "/workflow-definitions", graph())

    accepted = start()
    run_id = accepted.json()["run_id"]
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()

    assert accepted.status_code == 202
    assert run["status"] == "completed"
    assert run["provider"] == "simulated"
    assert run["workflow_version"] == 1
    assert [(s["agent"], s["status"], s["output"]) for s in run["steps"]] == [
        ("draft", "completed", "Sample output from Copywriter (not AI-generated)."),
        ("review", "completed", "Sample output from Reviewer (not AI-generated)."),
        ("polish", "completed", "Sample output from Copywriter (not AI-generated)."),
    ]
    assert run["steps"][1]["skills"] == ["copy-review"]
    assert saved_run(run_id).workflow_version == 1
    assert saved_run(run_id).workflow_id == "launch"
    assert [(e["step"], e["status"]) for e in saved_events(run_id)] == [
        ("draft", "started"),
        ("draft", "completed"),
        ("review", "started"),
        ("review", "completed"),
        ("polish", "started"),
        ("polish", "completed"),
    ]
    events = call("GET", f"/workflows/launch/runs/{run_id}/events").json()
    assert [e["step"] for e in events][:2] == ["draft", "draft"]
    stream = call("GET", f"/workflows/launch/runs/{run_id}/events/stream")
    assert stream.status_code == 200
    assert '"step":"polish","status":"completed"' in stream.text
    listed = call("GET", "/workflows/launch/runs").json()
    assert listed == [
        {"run_id": run_id, "status": "completed", "provider": "simulated"}
    ]


def test_a_run_keeps_the_version_it_started_with():
    call("POST", "/workflow-definitions", graph())
    first = start().json()["run_id"]
    call("PUT", "/workflow-definitions/launch", graph(name="Renamed", version=1))
    second = start().json()["run_id"]

    assert (
        call("GET", f"/workflows/launch/runs/{first}").json()["workflow_version"] == 1
    )
    assert (
        call("GET", f"/workflows/launch/runs/{second}").json()["workflow_version"] == 2
    )


class FakeOllama:
    calls: ClassVar[list] = []
    fail_on: int | None = None

    def __init__(self, host, port, *, timeout):
        self.call = {"host": host, "timeout": timeout}

    def request(self, _method, _path, *, body, headers):
        self.call.update(json.loads(body))
        FakeOllama.calls.append(self.call)

    def getresponse(self):
        return self

    @property
    def status(self):
        return 503 if len(FakeOllama.calls) == FakeOllama.fail_on else 200

    def read(self):
        return json.dumps({"response": f"Output {len(FakeOllama.calls)}"}).encode()

    def close(self):
        pass


@pytest.fixture
def fake_ollama(monkeypatch):
    FakeOllama.calls = []
    FakeOllama.fail_on = None
    monkeypatch.setattr("http.client.HTTPConnection", FakeOllama)
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    return FakeOllama


def test_each_node_gets_the_brief_and_its_dependencies_outputs(fake_ollama):
    call("POST", "/workflow-definitions", graph())

    run_id = start().json()["run_id"]
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()

    assert run["provider"] == "ollama"
    assert [s["output"] for s in run["steps"]] == ["Output 1", "Output 2", "Output 3"]
    draft, review, polish = fake_ollama.calls
    assert all(c["host"] == "127.0.0.1" for c in fake_ollama.calls)
    assert draft["prompt"] == "Brief:\nWrite a coffee ad."
    assert review["prompt"] == (
        "Brief:\nWrite a coffee ad.\n\nOutput of draft:\nOutput 1"
    )
    assert polish["prompt"].endswith("Output of review:\nOutput 2")
    assert review["system"].startswith("You are Reviewer. Reviews drafts")
    assert "## Skill: copy-review" in review["system"]
    assert draft["model"] == "llama3.2:3b"


def test_a_failed_node_skips_the_nodes_after_it(fake_ollama):
    fake_ollama.fail_on = 2
    call("POST", "/workflow-definitions", graph())

    run_id = start().json()["run_id"]
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()

    assert run["status"] == "failed"
    assert [s["status"] for s in run["steps"]] == ["completed", "failed", "skipped"]
    failed = [e for e in saved_events(run_id) if e["status"] == "failed"]
    assert failed == [
        {**failed[0], "step": "review", "reason": "provider_error"},
    ]


def test_a_graph_that_became_invalid_does_not_run(profiles_dir):
    call(
        "POST",
        "/agent-profiles",
        {"id": "helper", "name": "Helper", "role": "Helps."},
    )
    call(
        "POST", "/workflow-definitions", graph(nodes=[node("help", "helper")], edges=[])
    )
    call(
        "PUT",
        "/agent-profiles/helper",
        {"id": "helper", "name": "Helper", "role": "Helps.", "status": "disabled"},
    )

    response = start()

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Invalid workflow: Node 'help' uses disabled agent 'helper'."
    }
    assert call("GET", "/workflows/launch/runs").json() == []


def test_unknown_workflows_and_other_workflows_runs_are_not_found():
    call("POST", "/workflow-definitions", graph())
    run_id = start().json()["run_id"]

    assert start("ghost").status_code == 404
    assert start("Bad_Id").status_code == 404
    assert call("GET", f"/workflows/copy-review/runs/{run_id}").status_code == 404
    assert call("GET", f"/workflows/ghost/runs/{run_id}").status_code == 404
    assert call("GET", f"/workflows/history/runs/{run_id}").status_code == 404


def test_a_finished_graph_run_cannot_be_cancelled():
    call("POST", "/workflow-definitions", graph())
    run_id = start().json()["run_id"]

    response = call("POST", f"/workflows/launch/runs/{run_id}/cancel")

    assert response.status_code == 409


def test_a_node_cannot_be_named_workflow():
    response = call(
        "POST", "/workflows/validate", graph(nodes=[node("workflow")], edges=[])
    )

    assert response.json()["errors"] == ["Node id 'workflow' is reserved."]


def test_a_run_is_cancelled_only_through_its_own_workflow(monkeypatch):
    call("POST", "/workflow-definitions", graph())
    call("POST", "/workflow-definitions", graph(id="other"))
    cancelled_through = {}

    async def blocked_node(*_args, **_kwargs):
        run_id = next(iter(main._background_runs))
        for path in ("copy-review", "other", "create-reel"):
            response = await client.post(f"/workflows/{path}/runs/{run_id}/cancel")
            cancelled_through[path] = response.status_code
        response = await client.post(f"/workflows/launch/runs/{run_id}/cancel")
        cancelled_through["launch"] = response.status_code
        return Completion("Draft")

    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    monkeypatch.setattr("app.generic_workflow.call_model", blocked_node)

    async def scenario():
        global client
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            accepted = await client.post(
                "/workflows/launch/runs/background", json={"brief": "Brief."}
            )
            return accepted.json()["run_id"]

    run_id = asyncio.run(scenario())

    assert cancelled_through == {
        "copy-review": 404,
        "other": 404,
        "create-reel": 404,
        "launch": 202,
    }
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()
    assert run["status"] == "cancelled"
