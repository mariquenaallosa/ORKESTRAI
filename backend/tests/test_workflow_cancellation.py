import asyncio
import json
from dataclasses import replace
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, workflow
from app.agents import AGENTS
from app.copywriter import COPYWRITER_ID
from app.ollama import OllamaError

RUNS = "/workflows/copy-review/runs"


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "WORKFLOW_RUNS_DIR", tmp_path)
    monkeypatch.setattr(main, "WORKFLOW_EVENTS_DIR", tmp_path)
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)
    return tmp_path


@pytest.mark.parametrize(
    ("phase", "late_error"),
    [
        ("queued", False),
        ("copywriter", False),
        ("copywriter", True),
        ("reviewer", False),
        ("reviewer", True),
    ],
)
def test_cancel_background_run(storage, monkeypatch, phase, late_error):
    run_id = uuid4()
    monkeypatch.setattr(main, "uuid4", lambda: run_id)
    agent = AGENTS[COPYWRITER_ID]
    execute = main.execute_background_copy_review

    async def exercise():
        blocked = asyncio.Event()
        release = asyncio.Event()
        called = []

        async def pause():
            blocked.set()
            await release.wait()

        async def background(*args):
            if phase == "queued":
                await pause()
            await execute(*args)

        async def copy(brief):
            called.append("copywriter")
            if phase == "copywriter":
                await pause()
                if late_error:
                    raise OllamaError("Late provider failure")
            return await agent.run(brief)

        async def review(*args):
            called.append("reviewer")
            await pause()
            if late_error:
                raise OllamaError("Late provider failure")
            return "Late review"

        monkeypatch.setattr(main, "execute_background_copy_review", background)
        monkeypatch.setitem(AGENTS, COPYWRITER_ID, replace(agent, run=copy))
        monkeypatch.setattr(workflow, "review_draft", review)
        path = f"{RUNS}/{run_id}"
        async with (
            AsyncClient(
                transport=ASGITransport(app=main.app), base_url="http://test"
            ) as client,
            asyncio.timeout(2),
            asyncio.TaskGroup() as tasks,
        ):
            start = tasks.create_task(
                client.post(f"{RUNS}/background", json={"brief": "Test brief"})
            )
            await blocked.wait()
            try:
                for _ in range(2):
                    response = await client.post(f"{path}/cancel")
                    assert response.status_code == 202
                assert (await client.get(path)).status_code == 404
            finally:
                release.set()
            assert (await start).status_code == 202
            detail = (await client.get(path)).json()
            assert detail["status"] == "cancelled"
            expected = {
                "queued": ([], ["skipped", "skipped"]),
                "copywriter": (["copywriter"], ["cancelled", "skipped"]),
                "reviewer": (["copywriter", "reviewer"], ["completed", "cancelled"]),
            }
            expected_calls, expected_statuses = expected[phase]
            assert called == expected_calls
            assert [step["status"] for step in detail["steps"]] == expected_statuses
            assert detail["steps"][1]["output"] is None
            assert bool(detail["steps"][0]["output"]) is (phase == "reviewer")
            assert (await client.get(RUNS)).json()[0]["status"] == "cancelled"
            saved = (storage / f"{run_id}.json").read_bytes()
            assert (await client.post(f"{path}/cancel")).status_code == 200
            assert (storage / f"{run_id}.json").read_bytes() == saved
            events = (await client.get(f"{path}/events")).json()
            assert [(event["step"], event["status"]) for event in events].count(
                ("workflow", "cancelled")
            ) == 1
            assert events[-1]["step"] == "workflow"
            assert events[-1]["status"] == "cancelled"
            response = await client.get(
                f"{path}/events/stream", headers={"Last-Event-ID": str(len(events) - 1)}
            )
            assert response.status_code == 200
            seq, data = response.text.strip().splitlines()
            assert seq == f"id: {len(events)}"
            assert json.loads(data.removeprefix("data: ")) == events[-1]

    asyncio.run(exercise())


@pytest.mark.parametrize("terminal", ["completed", "failed"])
def test_cancel_does_not_change_existing_results_or_create_unknown_runs(
    storage, monkeypatch, terminal
):
    if terminal == "failed":

        async def fail_copywriter(brief):
            raise OllamaError("Provider failure")

        monkeypatch.setitem(
            AGENTS, COPYWRITER_ID, replace(AGENTS[COPYWRITER_ID], run=fail_copywriter)
        )

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            assert (await client.post(f"{RUNS}/{uuid4()}/cancel")).status_code == 404
            assert not list(storage.iterdir())
            sync_status = 201 if terminal == "completed" else 502
            for path, status in [(RUNS, sync_status), (f"{RUNS}/background", 202)]:
                started = await client.post(path, json={"brief": "Test brief"})
                assert started.status_code == status
                run_id = started.json()["run_id"]
                artifact = storage / f"{run_id}.json"
                before = artifact.read_bytes()
                response = await client.post(f"{RUNS}/{run_id}/cancel")
                assert response.status_code == 409
                assert response.json() == {"detail": "Workflow run already finished."}
                assert artifact.read_bytes() == before
                assert (await client.get(f"{RUNS}/{run_id}")).json()[
                    "status"
                ] == terminal

    asyncio.run(exercise())
