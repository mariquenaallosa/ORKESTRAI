import asyncio
import json

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main
from app.workflow import WorkflowStep, workflow_status


@pytest.fixture(autouse=True)
def event_storage(tmp_path_factory, monkeypatch):
    events = tmp_path_factory.mktemp("workflow-events")
    monkeypatch.setattr(main, "WORKFLOW_EVENTS_DIR", events, raising=False)
    return events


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


def assert_saved(tmp_path, run):
    artifact = tmp_path / f"{run['run_id']}.json"
    assert list(tmp_path.iterdir()) == [artifact]
    assert json.loads(artifact.read_text()) == {**run, "brief": "Write a coffee ad."}


def read_events(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_simulated_workflow(tmp_path, monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)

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
        },
        {
            "agent": "reviewer",
            "status": "completed",
            "output": "Sample review (not AI-generated).",
        },
    ]
    assert_saved(tmp_path, run)


@pytest.mark.parametrize("fail_on_call", [None, 1, 2])
def test_ollama_workflow_passes_the_draft_and_stops_on_failure(
    tmp_path, monkeypatch, fail_on_call, event_storage
):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    prompts = []

    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass

        def request(self, _method, _path, *, body, headers):
            (path,) = event_storage.glob("*.jsonl")
            events = read_events(path)
            expected_agent = "copywriter" if not prompts else "reviewer"
            assert (events[-1]["step"], events[-1]["status"]) == (
                expected_agent,
                "started",
            )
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
            {"agent": "copywriter", "status": "failed", "output": None},
            {"agent": "reviewer", "status": "skipped", "output": None},
        ]
    else:
        assert len(prompts) == 2
        assert prompts[1]["prompt"] == (
            "Brief:\nWrite a coffee ad.\n\nDraft:\nCoffee, freshly brewed."
        )
        assert prompts[1]["system"] != prompts[0]["system"]
        assert run["steps"][0] == {
            "agent": "copywriter",
            "status": "completed",
            "output": "Coffee, freshly brewed.",
        }
        assert run["steps"][1] == {
            "agent": "reviewer",
            "status": "failed" if fail_on_call else "completed",
            "output": None if fail_on_call else "Clear and short.",
        }
    assert_saved(tmp_path, run)
    events = read_events(event_storage / f"{run['run_id']}.jsonl")
    assert all(event["run_id"] == run["run_id"] for event in events)
    assert all(event["timestamp"] for event in events)
    assert all(
        set(event) <= {"run_id", "step", "status", "timestamp", "reason"}
        for event in events
    )
    expected = [("copywriter", "started")]
    if fail_on_call == 1:
        expected.extend([("copywriter", "failed"), ("reviewer", "skipped")])
    else:
        expected.extend(
            [
                ("copywriter", "completed"),
                ("reviewer", "started"),
                ("reviewer", "failed" if fail_on_call == 2 else "completed"),
            ]
        )
    assert [(event["step"], event["status"]) for event in events] == expected
    assert [event["reason"] for event in events if event["status"] == "failed"] == (
        ["provider_error"] if fail_on_call else []
    )


def test_workflow_does_not_publish_partial_json_on_write_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    with monkeypatch.context() as write_failure:

        def fail_after_partial_write(_artifact, file, **_kwargs):
            file.write('{"run_id":')
            file.flush()
            raise OSError("simulated disk write failure")

        write_failure.setattr(main.json, "dump", fail_after_partial_write)
        response = post_workflow(raise_app_exceptions=False)

    assert response.status_code == 500
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("earlier_status", ["failed", "skipped"])
def test_later_success_does_not_hide_an_incomplete_required_step(earlier_status):
    steps = [
        WorkflowStep(agent="copywriter", status=earlier_status),
        WorkflowStep(agent="reviewer", status="completed"),
    ]

    assert workflow_status(steps) == "failed"


def test_reads_saved_workflow_without_rerunning_it(tmp_path, monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    created = post_workflow()
    assert created.status_code == 201
    run = created.json()
    artifact = tmp_path / f"{run['run_id']}.json"
    saved = artifact.read_bytes()

    async def unexpected_run(_brief):
        pytest.fail("Reading a stored run must not execute the workflow")

    monkeypatch.setattr(main, "run_copy_review", unexpected_run)

    response = get_workflow(run["run_id"])

    assert response.status_code == 200
    assert response.json() == run
    assert list(tmp_path.iterdir()) == [artifact]
    assert artifact.read_bytes() == saved


def test_unknown_workflow_run_returns_404(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)

    response = get_workflow("00000000-0000-4000-8000-000000000001")

    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow run not found."}
    assert not list(tmp_path.iterdir())


def test_invalid_workflow_run_id_returns_422(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)

    response = get_workflow("not-a-uuid")

    assert response.status_code == 422
    assert not list(tmp_path.iterdir())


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


def test_lists_saved_workflows_without_including_content(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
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
    for run in reversed(summaries):
        (tmp_path / f"{run['run_id']}.json").write_text(
            json.dumps({**run, "brief": "Internal brief", "steps": []}),
            encoding="utf-8",
        )
    (tmp_path / "partial.tmp").write_text("{", encoding="utf-8")

    async def unexpected_run(_brief):
        pytest.fail("Listing stored runs must not execute the workflow")

    monkeypatch.setattr(main, "run_copy_review", unexpected_run)
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}

    response = list_workflows()

    assert response.status_code == 200
    assert response.json() == summaries
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == before


def test_lists_no_runs_before_storage_exists(tmp_path, monkeypatch):
    runs = tmp_path / "missing"
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", runs)

    response = list_workflows()

    assert response.status_code == 200
    assert response.json() == []
    assert not runs.exists()


def test_reads_saved_events_in_order(tmp_path, monkeypatch, event_storage):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    created = post_workflow()
    assert created.status_code == 201
    run_id = created.json()["run_id"]
    path = event_storage / f"{run_id}.jsonl"
    events = read_events(path)
    with path.open("a", encoding="utf-8") as file:
        file.write('{"incomplete":')
    before = path.read_bytes()

    response = get_workflow(run_id, events=True)

    assert response.status_code == 200
    assert response.json() == events
    assert path.read_bytes() == before


def test_missing_workflow_events_returns_404(event_storage):
    response = get_workflow("00000000-0000-4000-8000-000000000001", events=True)

    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow events not found."}
    assert not list(event_storage.iterdir())


@pytest.mark.parametrize("failure_at", [None, "copywriter", "reviewer"])
def test_background_run_sends_its_id_before_calling_provider(
    tmp_path, monkeypatch, event_storage, failure_at
):
    from app import workflow
    from app.agents import RegisteredAgent
    from app.copywriter import CopywriterRun
    from app.ollama import OllamaError

    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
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
        assert not list(tmp_path.iterdir())
        events = read_events(event_storage / f"{run_id}.jsonl")
        assert [(event["step"], event["status"]) for event in events] == [
            ("copywriter", "started")
        ]
        if failure_at == "copywriter":
            raise OllamaError
        return CopywriterRun(run_id=run_id, draft="Draft")

    async def reviewer(_provider, _brief, draft):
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


def test_background_result_write_failure_is_visible_by_run_id(
    tmp_path, monkeypatch, event_storage
):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)

    def fail_result_write(_artifact, _file, **_kwargs):
        raise OSError("simulated result write failure")

    monkeypatch.setattr(main.json, "dump", fail_result_write)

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
            assert (event_storage / f"{run_id}.result-unavailable").is_file()
            assert not list(tmp_path.iterdir())

    asyncio.run(request())
