import asyncio
import json
from uuid import UUID

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from app import main, storage
from app.workflow import WorkflowRun, WorkflowStep, workflow_status
from tests.conftest import (
    all_saved_events,
    all_saved_run_ids,
    saved_events,
    saved_run,
)


def post_workflow(*, raise_app_exceptions=True):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(
                app=main.app, raise_app_exceptions=raise_app_exceptions
            ),
            base_url="http://testserver",
        ) as client:
            return await client.post(
                "/workflows/copy-review/runs",
                json={"brief": "  Write a coffee ad.  "},
            )

    return asyncio.run(request())


def assert_saved(run):
    row = saved_run(run["run_id"])
    assert row.brief == "Write a coffee ad."
    assert (
        WorkflowRun(
            run_id=row.run_id, provider=row.provider, status=row.status, steps=row.steps
        ).model_dump(mode="json")
        == run
    )
    assert [summary["run_id"] for summary in list_workflows().json()] == [run["run_id"]]


def fail_result_writes():
    """Make saving a workflow result fail inside its database transaction."""

    def fail(_connection, _cursor, statement, *_args):
        if statement.startswith("UPDATE workflow_runs SET status=?, provider=?"):
            raise OperationalError(statement, {}, Exception("disk full"))

    engine = main.database()
    event.listen(engine, "before_cursor_execute", fail)
    return lambda: event.remove(engine, "before_cursor_execute", fail)


def test_simulated_workflow(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)

    response = post_workflow()

    assert response.status_code == 201
    run = response.json()
    assert run["provider"] == "simulated"
    assert run["status"] == "completed"
    assert run["steps"] == [
        {
            "agent": "copywriter",
            "status": "completed",
            "output": "Sample draft (not AI-generated).",
            "skills": ["copywriting"],
            "tools": [
                {
                    "tool": "text_stats",
                    "status": "completed",
                    "output": {"words": 4, "characters": 32, "lines": 1},
                    "reason": None,
                }
            ],
        },
        {
            "agent": "reviewer",
            "status": "completed",
            "output": "Sample review (not AI-generated).",
            "skills": ["copy-review"],
            "tools": [],
        },
    ]
    assert_saved(run)


@pytest.mark.parametrize("fail_on_call", [None, 1, 2])
def test_ollama_workflow_passes_the_draft_and_stops_on_failure(
    monkeypatch, fail_on_call
):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    prompts = []

    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass

        def request(self, _method, _path, *, body, headers):
            events = all_saved_events()
            expected_agent = "copywriter" if not prompts else "reviewer"
            assert tuple(events[-1]) == (expected_agent, "started")
            prompts.append(json.loads(body))

        def getresponse(self):
            return self

        @property
        def status(self):
            return 503 if len(prompts) == fail_on_call else 200

        def read(self):
            text = (
                "Coffee, freshly brewed." if len(prompts) == 1 else "Clear and short."
            )
            return json.dumps({"response": text, "done": True}).encode()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    response = post_workflow()

    assert response.status_code == (502 if fail_on_call else 201)
    run = response.json()
    assert run["provider"] == "ollama"
    assert run["status"] == ("failed" if fail_on_call else "completed")
    assert prompts[0]["prompt"] == "Write a coffee ad."
    if fail_on_call == 1:
        assert len(prompts) == 1
        assert run["steps"] == [
            {
                "agent": "copywriter",
                "status": "failed",
                "output": None,
                "skills": ["copywriting"],
                "tools": [],
            },
            {
                "agent": "reviewer",
                "status": "skipped",
                "output": None,
                "skills": [],
                "tools": [],
            },
        ]
    else:
        assert len(prompts) == 2
        assert prompts[1]["prompt"] == (
            "Brief:\nWrite a coffee ad.\n\nDraft:\nCoffee, freshly brewed."
            "\n\nDraft statistics: 3 words, 23 characters, 1 lines."
        )
        assert prompts[1]["system"] != prompts[0]["system"]
        assert run["steps"][0] == {
            "agent": "copywriter",
            "status": "completed",
            "output": "Coffee, freshly brewed.",
            "skills": ["copywriting"],
            "tools": [
                {
                    "tool": "text_stats",
                    "status": "completed",
                    "output": {"words": 3, "characters": 23, "lines": 1},
                    "reason": None,
                }
            ],
        }
        assert run["steps"][1] == {
            "agent": "reviewer",
            "status": "failed" if fail_on_call else "completed",
            "output": None if fail_on_call else "Clear and short.",
            "skills": ["copy-review"],
            "tools": [],
        }
    assert_saved(run)
    events = saved_events(run["run_id"])
    assert all(event["run_id"] == run["run_id"] for event in events)
    assert all(event["timestamp"] for event in events)
    assert all(
        set(event)
        <= {"run_id", "step", "status", "timestamp", "reason", "skills", "tool"}
        for event in events
    )
    expected = [("copywriter", "started")]
    if fail_on_call == 1:
        expected.extend([("copywriter", "failed"), ("reviewer", "skipped")])
    else:
        expected.extend(
            [
                ("copywriter", "tool_completed"),
                ("copywriter", "completed"),
                ("reviewer", "started"),
                ("reviewer", "failed" if fail_on_call == 2 else "completed"),
            ]
        )
    assert [(event["step"], event["status"]) for event in events] == expected
    assert [event["reason"] for event in events if event["status"] == "failed"] == (
        ["provider_error"] if fail_on_call else []
    )


def test_workflow_does_not_publish_a_partial_result_on_write_failure(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    restore = fail_result_writes()
    try:
        response = post_workflow(raise_app_exceptions=False)
    finally:
        restore()

    assert response.status_code == 500
    assert list_workflows().json() == []
    (run_id,) = all_saved_run_ids()
    assert saved_run(run_id).status == "running"
    assert saved_run(run_id).steps is None
    assert get_workflow(run_id).status_code == 404


@pytest.mark.parametrize("earlier_status", ["failed", "skipped"])
def test_later_success_does_not_hide_an_incomplete_required_step(earlier_status):
    steps = [
        WorkflowStep(agent="copywriter", status=earlier_status),
        WorkflowStep(agent="reviewer", status="completed"),
    ]

    assert workflow_status(steps) == "failed"


def test_reads_saved_workflow_without_rerunning_it(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    created = post_workflow()
    assert created.status_code == 201
    run = created.json()
    saved = saved_run(run["run_id"])

    async def unexpected_run(_brief):
        pytest.fail("Reading a stored run must not execute the workflow")

    monkeypatch.setattr(main, "run_copy_review", unexpected_run)

    response = get_workflow(run["run_id"])

    assert response.status_code == 200
    assert response.json() == run
    assert list_workflows().json() == [
        {"run_id": run["run_id"], "status": "completed", "provider": "simulated"}
    ]
    assert saved_run(run["run_id"]) == saved


def test_unknown_workflow_run_returns_404():
    response = get_workflow("00000000-0000-4000-8000-000000000001")

    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow run not found."}
    assert saved_run("00000000-0000-4000-8000-000000000001") is None


def test_invalid_workflow_run_id_returns_422():
    response = get_workflow("not-a-uuid")

    assert response.status_code == 422
    assert list_workflows().json() == []


def get_workflow(run_id, *, events=False):
    suffix = "/events" if events else ""

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.get(f"/workflows/copy-review/runs/{run_id}{suffix}")

    return asyncio.run(request())


def list_workflows():
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.get("/workflows/copy-review/runs")

    return asyncio.run(request())


def test_lists_saved_workflows_without_including_content(monkeypatch):
    summaries = [
        {
            "run_id": "00000000-0000-4000-8000-000000000001",
            "status": "completed",
            "provider": "simulated",
        },
        {
            "run_id": "00000000-0000-4000-8000-000000000002",
            "status": "failed",
            "provider": "ollama",
        },
    ]
    engine = main.database()
    for run in reversed(summaries):
        storage.create_run(
            engine,
            run_id=UUID(run["run_id"]),
            workflow_id="copy-review",
            brief="Internal brief",
        )
        storage.save_result(engine, WorkflowRun(**run, steps=[]))
    # Runs without a saved result are not listed.
    storage.create_run(
        engine,
        run_id=UUID("00000000-0000-4000-8000-000000000003"),
        workflow_id="copy-review",
        brief="Still running",
    )
    unavailable = UUID("00000000-0000-4000-8000-000000000004")
    storage.create_run(
        engine, run_id=unavailable, workflow_id="copy-review", brief="Not saved"
    )
    storage.mark_result_unavailable(engine, unavailable)

    async def unexpected_run(_brief):
        pytest.fail("Listing stored runs must not execute the workflow")

    monkeypatch.setattr(main, "run_copy_review", unexpected_run)
    before = [saved_run(run["run_id"]) for run in summaries]

    response = list_workflows()

    assert response.status_code == 200
    assert response.json() == summaries
    assert [saved_run(run["run_id"]) for run in summaries] == before


def test_lists_no_runs_before_any_run_is_saved():
    response = list_workflows()

    assert response.status_code == 200
    assert response.json() == []


def test_reads_saved_events_in_order(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    created = post_workflow()
    assert created.status_code == 201
    run_id = created.json()["run_id"]
    events = saved_events(run_id)

    response = get_workflow(run_id, events=True)

    assert response.status_code == 200
    assert response.json() == events
    assert [(event["step"], event["status"]) for event in events] == [
        ("copywriter", "started"),
        ("copywriter", "tool_completed"),
        ("copywriter", "completed"),
        ("reviewer", "started"),
        ("reviewer", "completed"),
    ]
    assert saved_events(run_id) == events


def test_missing_workflow_events_returns_404():
    response = get_workflow("00000000-0000-4000-8000-000000000001", events=True)

    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow events not found."}
    assert all_saved_events() == []


@pytest.mark.parametrize("failure_at", [None, "copywriter", "reviewer"])
def test_background_run_sends_its_id_before_calling_provider(monkeypatch, failure_at):
    from app import workflow
    from app.agents import RegisteredAgent
    from app.copywriter import CopywriterRun
    from app.ollama import OllamaError

    sent = []

    async def copywriter(_brief):
        response_body = [
            message
            for message in sent
            if message["type"] == "http.response.body"
            and not message.get("more_body", False)
        ]
        assert len(response_body) == 1
        run_id = json.loads(response_body[0]["body"])["run_id"]
        assert saved_run(run_id).status == "running"
        events = saved_events(run_id)
        assert [(event["step"], event["status"]) for event in events] == [
            ("copywriter", "started")
        ]
        if failure_at == "copywriter":
            raise OllamaError
        return CopywriterRun(run_id=run_id, draft="Draft")

    async def reviewer(_provider, _brief, draft, _context):
        assert failure_at != "copywriter"
        assert draft == "Draft"
        if failure_at == "reviewer":
            raise OllamaError
        return "Feedback"

    monkeypatch.setattr(workflow, "review_draft", reviewer)

    monkeypatch.setattr(
        workflow,
        "registered_agents",
        lambda: {"copywriter": RegisteredAgent(provider="simulated", run=copywriter)},
    )

    async def observed_app(scope, receive, send):
        async def record(message):
            await send(message)
            sent.append(message)

        await main.app(scope, receive, record)

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=observed_app), base_url="http://testserver"
        ) as client:
            accepted = await client.post(
                "/workflows/copy-review/runs/background",
                json={"brief": "Write a coffee ad."},
            )
            assert accepted.status_code == 202
            assert set(accepted.json()) == {"run_id"}
            run_id = accepted.json()["run_id"]
            detail = await client.get(f"/workflows/copy-review/runs/{run_id}")
            timeline = await client.get(f"/workflows/copy-review/runs/{run_id}/events")
            assert detail.status_code == timeline.status_code == 200
            assert detail.json()["run_id"] == run_id
            assert detail.json()["status"] == ("failed" if failure_at else "completed")
            assert detail.json()["steps"][0]["output"] == (
                None if failure_at == "copywriter" else "Draft"
            )
            assert detail.json()["steps"][1]["output"] == (
                None if failure_at else "Feedback"
            )
            expected = [("copywriter", "started")]
            if failure_at == "copywriter":
                expected += [("copywriter", "failed"), ("reviewer", "skipped")]
            else:
                expected += [
                    ("copywriter", "tool_completed"),
                    ("copywriter", "completed"),
                    ("reviewer", "started"),
                    ("reviewer", "failed" if failure_at else "completed"),
                ]
            events = timeline.json()
            assert [(event["step"], event["status"]) for event in events] == expected
            assert all(event["run_id"] == run_id for event in events)
            assert [
                event["reason"] for event in events if event["status"] == "failed"
            ] == (["provider_error"] if failure_at else [])

    asyncio.run(request())


def test_background_result_write_failure_is_visible_by_run_id(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    restore = fail_result_writes()

    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            accepted = await client.post(
                "/workflows/copy-review/runs/background",
                json={"brief": "Write a coffee ad."},
            )
            assert accepted.status_code == 202
            run_id = accepted.json()["run_id"]
            detail = await client.get(f"/workflows/copy-review/runs/{run_id}")
            events = await client.get(f"/workflows/copy-review/runs/{run_id}/events")
            assert detail.status_code == 500
            assert detail.json() == {"detail": "Workflow result could not be saved."}
            assert events.status_code == 200
            assert events.json()[-1]["status"] == "completed"
            assert saved_run(run_id).status == "result_unavailable"
            assert saved_run(run_id).steps is None
            assert (await client.get("/workflows/copy-review/runs")).json() == []

    try:
        asyncio.run(request())
    finally:
        restore()
