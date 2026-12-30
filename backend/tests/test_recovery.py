import asyncio
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, storage, workflow
from app.agents import RegisteredAgent
from tests.conftest import saved_events, saved_run
from tests.test_agent_admin import call

RUNS = "/workflows/copy-review/runs"


class Crash(BaseException):
    """Stands in for the process dying in the middle of a step."""


def restart():
    async def start():
        async with main.app.router.lifespan_context(main.app):
            pass

    asyncio.run(start())


@pytest.fixture(autouse=True)
def simulated(monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)


def crash_reviewer(monkeypatch):
    async def reviewer(*_args):
        raise Crash

    monkeypatch.setattr(workflow, "review_draft", reviewer)


def copy_review_interrupted_in_the_reviewer(monkeypatch):
    """Start copy-review and let the process die while the reviewer runs."""
    original = workflow.review_draft
    crash_reviewer(monkeypatch)
    run_id = uuid4()
    with pytest.raises(Crash):
        asyncio.run(main.execute_and_save_copy_review("Write a coffee ad.", run_id))
    monkeypatch.setattr(workflow, "review_draft", original)
    return run_id


def test_each_step_is_checkpointed_as_soon_as_it_finishes(monkeypatch):
    run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)

    assert saved_run(run_id).status == "running"
    (checkpoint,) = storage.checkpoints(main.database(), run_id).values()
    assert checkpoint.agent == "copywriter"
    assert checkpoint.status == "completed"
    assert checkpoint.output == "Sample draft (not AI-generated)."
    assert [tool.tool for tool in checkpoint.tools] == ["text_stats"]


def test_a_restart_marks_running_runs_as_interrupted(monkeypatch):
    run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)
    finished = call("POST", RUNS, {"brief": "Another ad."}).json()

    restart()

    assert saved_run(run_id).status == "interrupted"
    assert saved_run(finished["run_id"]).status == "completed"
    assert [(e["step"], e["status"]) for e in saved_events(run_id)] == [
        ("copywriter", "started"),
        ("copywriter", "tool_completed"),
        ("copywriter", "completed"),
        ("reviewer", "started"),
        ("workflow", "interrupted"),
    ]
    run = call("GET", f"{RUNS}/{run_id}")
    assert run.status_code == 200
    assert run.json()["status"] == "interrupted"
    assert [step["agent"] for step in run.json()["steps"]] == ["copywriter"]
    listed = {item["run_id"]: item["status"] for item in call("GET", RUNS).json()}
    assert listed[str(run_id)] == "interrupted"
    stream = call("GET", f"{RUNS}/{run_id}/events/stream")
    assert stream.status_code == 200
    assert stream.text.count("data:") == 5


def test_a_resume_runs_only_the_missing_steps(monkeypatch):
    uninterrupted = call("POST", RUNS, {"brief": "Write a coffee ad."}).json()
    run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)
    restart()

    async def no_second_draft(_brief):
        raise AssertionError("the checkpointed draft must not be written again")

    reviewed = []
    original_review = workflow.review_draft

    async def review(provider, brief, draft, context):
        reviewed.append((draft, context.stats))
        return await original_review(provider, brief, draft, context)

    monkeypatch.setattr(
        workflow,
        "registered_agents",
        lambda: {
            "copywriter": RegisteredAgent(provider="simulated", run=no_second_draft)
        },
    )
    monkeypatch.setattr(workflow, "review_draft", review)

    response = call("POST", f"{RUNS}/{run_id}/resume")

    assert response.status_code == 202
    assert response.json() == {"run_id": str(run_id)}
    run = call("GET", f"{RUNS}/{run_id}").json()
    assert run["status"] == "completed"
    assert run["steps"] == uninterrupted["steps"]
    assert run["provider"] == uninterrupted["provider"]
    (draft, stats) = reviewed[0]
    assert len(reviewed) == 1
    assert draft == "Sample draft (not AI-generated)."
    assert stats is not None and stats.words == 4
    assert [(e["step"], e["status"]) for e in saved_events(run_id)][-4:] == [
        ("workflow", "interrupted"),
        ("workflow", "resumed"),
        ("reviewer", "started"),
        ("reviewer", "completed"),
    ]


@pytest.mark.parametrize("status", ["completed", "running"])
def test_only_interrupted_runs_can_be_resumed(status, monkeypatch):
    if status == "completed":
        run_id = call("POST", RUNS, {"brief": "Write a coffee ad."}).json()["run_id"]
    else:
        run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)

    response = call("POST", f"{RUNS}/{run_id}/resume")

    assert response.status_code == 409
    assert response.json() == {"detail": "Only interrupted runs can be resumed."}
    assert saved_run(run_id).status == status


def test_a_run_is_resumed_only_through_its_own_workflow(monkeypatch):
    run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)
    restart()

    for path in (
        f"/workflows/launch/runs/{run_id}/resume",
        f"/workflows/create-reel/runs/{run_id}/resume",
        f"{RUNS}/{uuid4()}/resume",
    ):
        assert call("POST", path).status_code == 404, path
    assert saved_run(run_id).status == "interrupted"


def test_two_simultaneous_resumes_produce_one_resumption(monkeypatch):
    run_id = copy_review_interrupted_in_the_reviewer(monkeypatch)
    restart()
    reviews = []

    async def review(*_args):
        reviews.append(1)
        await asyncio.sleep(0.05)
        return "Feedback"

    monkeypatch.setattr(workflow, "review_draft", review)

    async def resume_twice():
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver"
        ) as client:
            return await asyncio.gather(
                client.post(f"{RUNS}/{run_id}/resume"),
                client.post(f"{RUNS}/{run_id}/resume"),
            )

    responses = asyncio.run(resume_twice())

    assert sorted(response.status_code for response in responses) == [202, 409]
    assert reviews == [1]
    assert saved_run(run_id).status == "completed"
    statuses = [e["status"] for e in saved_events(run_id) if e["step"] == "workflow"]
    assert statuses == ["interrupted", "resumed"]


def graph(nodes, edges):
    return {
        "id": "launch",
        "name": "Launch",
        "nodes": [{"id": node, "agent": "copywriter"} for node in nodes],
        "edges": [{"source": source, "target": target} for source, target in edges],
    }


def test_a_saved_workflow_resumes_with_the_version_it_started_with():
    first = graph(["draft", "polish"], [("draft", "polish")])
    assert call("POST", "/workflow-definitions", first).status_code == 201
    run_id = uuid4()
    storage.create_run(
        main.database(),
        run_id=run_id,
        workflow_id="launch",
        brief="Brief.",
        workflow_version=1,
    )
    storage.save_checkpoint(
        main.database(),
        run_id,
        workflow.WorkflowStep(
            agent="draft", status="completed", output="Saved draft", skills=[]
        ),
    )
    edited = graph(["draft", "polish", "extra"], [("draft", "polish")])
    assert call("PUT", "/workflow-definitions/launch", edited).status_code == 200
    restart()

    response = call("POST", f"/workflows/launch/runs/{run_id}/resume")

    assert response.status_code == 202
    run = call("GET", f"/workflows/launch/runs/{run_id}").json()
    assert run["status"] == "completed"
    assert run["workflow_version"] == 1
    assert [step["agent"] for step in run["steps"]] == ["draft", "polish"]
    assert [step["output"] for step in run["steps"]] == [
        "Saved draft",
        "Sample output from Copywriter (not AI-generated).",
    ]


def test_create_reel_runs_are_marked_interrupted_but_not_resumed():
    run_id = uuid4()
    storage.create_run(
        main.database(), run_id=run_id, workflow_id="create-reel", brief="{}"
    )

    restart()

    assert saved_run(run_id).status == "interrupted"
    assert call("POST", f"/workflows/create-reel/runs/{run_id}/resume").status_code == (
        404
    )


@pytest.mark.parametrize("status", ["cancelled", "skipped", "failed"])
def test_a_step_that_did_not_complete_runs_again_on_resume(status):
    run_id = uuid4()
    storage.create_run(
        main.database(), run_id=run_id, workflow_id="copy-review", brief="Ad."
    )
    for agent, step_status in (("copywriter", "completed"), ("reviewer", status)):
        storage.save_checkpoint(
            main.database(),
            run_id,
            workflow.WorkflowStep(
                agent=agent,
                status=step_status,
                output="Saved draft" if agent == "copywriter" else None,
                skills=[],
            ),
        )
    restart()

    assert call("POST", f"{RUNS}/{run_id}/resume").status_code == 202

    run = call("GET", f"{RUNS}/{run_id}").json()
    assert run["status"] == "completed"
    assert [(step["agent"], step["status"]) for step in run["steps"]] == [
        ("copywriter", "completed"),
        ("reviewer", "completed"),
    ]
    assert run["steps"][0]["output"] == "Saved draft"
