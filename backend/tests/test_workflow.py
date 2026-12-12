import asyncio
import json

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main
from app.workflow import WorkflowStep, workflow_status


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
    tmp_path, monkeypatch, fail_on_call
):
    monkeypatch.setenv("ORKESTRAI_PROVIDER", "ollama")
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    prompts = []

    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass

        def request(self, _method, _path, *, body, headers):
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


def get_workflow(run_id):
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await client.get(f"/workflows/copy-review/runs/{run_id}")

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
