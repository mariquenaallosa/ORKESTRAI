import asyncio
import json
from typing import ClassVar

import pytest

from app import main, workflow
from tests.conftest import saved_events
from tests.test_agent_admin import call
from tests.test_providers import edit_profile


class FlakyOllama:
    """Answer Ollama requests with the queued statuses, then with 200."""

    statuses: ClassVar[list[int]] = []
    requests: ClassVar[int] = 0

    def __init__(self, _host, _port, *, timeout):
        pass

    def request(self, _method, _path, *, body=None, headers=None):
        FlakyOllama.requests += 1

    def getresponse(self):
        self.status = FlakyOllama.statuses.pop(0) if FlakyOllama.statuses else 200
        return self

    def read(self):
        return json.dumps({"response": f"Answer {FlakyOllama.requests}"}).encode()

    def close(self):
        pass


@pytest.fixture
def flaky(monkeypatch):
    FlakyOllama.statuses = []
    FlakyOllama.requests = 0
    monkeypatch.setattr("http.client.HTTPConnection", FlakyOllama)
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    return FlakyOllama


def limits(max_retries):
    return {"max_retries": max_retries, "timeout_seconds": 30}


def step_events(run_id, step):
    return [
        (event["status"], event.get("reason"))
        for event in saved_events(run_id)
        if event["step"] == step
    ]


def test_a_provider_that_fails_once_is_retried_and_completes(flaky):
    edit_profile("reviewer", provider="ollama", limits=limits(2))
    flaky.statuses = [503]

    run = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."}).json()

    assert run["status"] == "completed"
    assert run["steps"][1]["output"] == "Answer 2"
    assert flaky.requests == 2
    assert step_events(run["run_id"], "reviewer") == [
        ("started", None),
        ("retrying", "provider_error"),
        ("completed", None),
    ]


def test_a_step_fails_once_its_retries_are_used_up(flaky):
    edit_profile("copywriter", provider="ollama", limits=limits(1))
    flaky.statuses = [503, 503, 503]

    response = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})

    assert response.status_code == 502
    run = response.json()
    assert [step["status"] for step in run["steps"]] == ["failed", "skipped"]
    assert flaky.requests == 2
    assert step_events(run["run_id"], "copywriter") == [
        ("started", None),
        ("retrying", "provider_error"),
        ("failed", "provider_error"),
    ]


def test_without_retries_a_failure_is_final(flaky):
    edit_profile("copywriter", provider="ollama", limits=limits(0))
    flaky.statuses = [503]

    response = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."})

    assert response.status_code == 502
    assert flaky.requests == 1
    assert step_events(response.json()["run_id"], "copywriter") == [
        ("started", None),
        ("failed", "provider_error"),
    ]


def test_tools_run_once_after_a_retried_draft(flaky):
    edit_profile("copywriter", provider="ollama", limits=limits(2))
    flaky.statuses = [503]

    run = call("POST", "/workflows/copy-review/runs", {"brief": "Coffee ad."}).json()

    copywriter = run["steps"][0]
    assert copywriter["output"] == "Answer 2"
    assert [tool["tool"] for tool in copywriter["tools"]] == ["text_stats"]
    statuses = [status for status, _ in step_events(run["run_id"], "copywriter")]
    assert statuses == ["started", "retrying", "tool_completed", "completed"]


def test_a_cancelled_run_does_not_retry(flaky, monkeypatch):
    edit_profile("copywriter", provider="ollama", limits=limits(3))
    flaky.statuses = [503, 503, 503]
    cancellation = asyncio.Event()
    original = workflow.call_model

    async def cancel_then_call(*args, **kwargs):
        cancellation.set()
        return await original(*args, **kwargs)

    monkeypatch.setattr(workflow, "call_model", cancel_then_call)
    events = []

    run = asyncio.run(
        workflow.run_copy_review(
            "Coffee ad.",
            run_id=main.uuid4(),
            record_event=events.append,
            cancellation=cancellation,
        )
    )

    assert run.status == "cancelled"
    assert flaky.requests == 1
    assert "retrying" not in [event.status for event in events]


def test_graph_nodes_retry_with_their_agent_limits(flaky):
    edit_profile("reviewer", provider="ollama", limits=limits(1))
    graph = {
        "id": "launch",
        "name": "Launch",
        "nodes": [{"id": "check", "agent": "reviewer"}],
        "edges": [],
    }
    assert call("POST", "/workflow-definitions", graph).status_code == 201
    flaky.statuses = [503]

    accepted = call("POST", "/workflows/launch/runs/background", {"brief": "Brief."})
    run_id = accepted.json()["run_id"]
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()

    assert run["status"] == "completed"
    assert run["steps"][0]["output"] == "Answer 2"
    assert step_events(run_id, "check") == [
        ("started", None),
        ("retrying", "provider_error"),
        ("completed", None),
    ]
