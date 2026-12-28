import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app import storage
from app.agents import registered_agents
from app.catalog import get_catalog
from app.copywriter import COPYWRITER_ID, CopywriterBrief, CopywriterRun
from app.database import get_engine
from app.events import EventBus
from app.ollama import OllamaError
from app.profiles import AgentProfile, ProfileError
from app.skills import Skill, SkillIssue
from app.tools import TOOLS
from app.workflow import (
    COPY_REVIEW,
    WorkflowRun,
    WorkflowRunSummary,
    WorkflowStepEvent,
    run_copy_review,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Fail at startup when an agent profile is invalid, assigns unknown items,
    # or is missing for an agent the workflow needs.
    profiles = get_catalog().profiles
    for task in COPY_REVIEW.tasks:
        if task.agent not in profiles:
            raise ProfileError(f"Missing agent profile: {task.agent}.")
    yield


app = FastAPI(title="ORKESTRAI", version="0.1.0a0", lifespan=lifespan)
logger = logging.getLogger(__name__)
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
RUNS_DIR = DATA_DIR / "runs"
DATABASE_PATH = DATA_DIR / "orkestrai.db"
WORKFLOW_STREAM_TIMEOUT = 30
event_bus = EventBus()
# Only the server event loop reads or updates pending cancellation flags.
_background_runs: dict[UUID, asyncio.Event] = {}


def database() -> Engine:
    return get_engine(DATABASE_PATH)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/agents")
async def list_agents() -> list[dict[str, str]]:
    return [
        {"id": agent_id, "provider": agent.provider}
        for agent_id, agent in registered_agents().items()
    ]


class SkillSummary(BaseModel):
    id: str
    name: str
    description: str
    path: str


class SkillCatalog(BaseModel):
    skills: list[SkillSummary]
    issues: list[SkillIssue]


@app.get("/skills")
async def list_skills() -> SkillCatalog:
    registry = get_catalog().skills
    return SkillCatalog(
        skills=[
            SkillSummary.model_validate(skill.model_dump())
            for skill in registry.skills.values()
        ],
        issues=registry.issues,
    )


@app.get("/skills/{skill_id}", responses={404: {"description": "Skill not found"}})
async def get_skill(skill_id: str) -> Skill:
    # Look the ID up in the registry; it is never used to build a file path.
    skill = get_catalog().skills.skills.get(skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="Skill not found.")
    return skill


@app.get("/tools")
async def list_tools() -> list[dict[str, Any]]:
    return [tool.describe() for tool in TOOLS.values()]


@app.get("/agent-profiles")
async def list_agent_profiles() -> list[AgentProfile]:
    return list(get_catalog().profiles.values())


@app.post(f"/agents/{COPYWRITER_ID}/runs", status_code=201)
async def create_copywriter_run(request: CopywriterBrief) -> CopywriterRun:
    try:
        run = await registered_agents()[COPYWRITER_ID].run(request.brief)
    except OllamaError as exc:
        raise HTTPException(
            status_code=502, detail="Ollama could not generate a draft."
        ) from exc
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {
        **run.model_dump(mode="json"),
        "brief": request.brief,
        "event": "agent.run.completed",
    }
    with (RUNS_DIR / f"{run.run_id}.json").open("x", encoding="utf-8") as file:
        json.dump(artifact, file, ensure_ascii=False)
    return run


def record_workflow_event(event: WorkflowStepEvent) -> None:
    event_bus.publish(database(), event)


class AcceptedWorkflowRun(BaseModel):
    run_id: UUID


async def execute_and_save_copy_review(
    brief: str, run_id: UUID, cancellation: asyncio.Event | None = None
) -> WorkflowRun:
    storage.create_run(
        database(), run_id=run_id, workflow_id=COPY_REVIEW.id, brief=brief
    )
    run = await run_copy_review(
        brief,
        run_id=run_id,
        record_event=record_workflow_event,
        cancellation=cancellation,
    )
    if run.status == "cancelled":
        record_workflow_event(
            WorkflowStepEvent(
                run_id=run_id,
                step="workflow",
                status="cancelled",
                timestamp=datetime.now(UTC),
            )
        )
    storage.save_result(database(), run)
    event_bus.notify(run_id)
    return run


@app.post(
    "/workflows/copy-review/runs",
    status_code=201,
    responses={502: {"model": WorkflowRun, "description": "A workflow step failed"}},
)
async def create_copy_review_run(
    request: CopywriterBrief, response: Response
) -> WorkflowRun:
    run = await execute_and_save_copy_review(request.brief, uuid4())
    if run.status == "failed":
        response.status_code = 502
    return run


async def execute_background_copy_review(brief: str, run_id: UUID) -> None:
    try:
        await execute_and_save_copy_review(brief, run_id, _background_runs.get(run_id))
    except (OSError, SQLAlchemyError):
        logger.exception("Could not save workflow run %s", run_id)
        try:
            storage.mark_result_unavailable(database(), run_id)
            event_bus.notify(run_id)
        except (OSError, SQLAlchemyError):
            logger.exception(
                "Could not record storage failure for workflow run %s", run_id
            )
    finally:
        _background_runs.pop(run_id, None)


@app.post("/workflows/copy-review/runs/background", status_code=202)
async def start_copy_review_run(
    request: CopywriterBrief, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    run_id = uuid4()
    _background_runs[run_id] = asyncio.Event()
    background_tasks.add_task(execute_background_copy_review, request.brief, run_id)
    return AcceptedWorkflowRun(run_id=run_id)


@app.get("/workflows/copy-review/runs")
async def list_copy_review_runs() -> list[WorkflowRunSummary]:
    return [
        WorkflowRunSummary(run_id=run.run_id, status=run.status, provider=run.provider)
        for run in storage.list_finished_runs(database())
    ]


@app.get(
    "/workflows/copy-review/runs/{run_id}",
    responses={
        404: {"description": "Workflow run not found"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def get_copy_review_run(run_id: UUID) -> WorkflowRun:
    run = storage.get_run(database(), run_id)
    if run is None or run.status == "running":
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    if run.status == "result_unavailable":
        raise HTTPException(
            status_code=500, detail="Workflow result could not be saved."
        )
    return WorkflowRun(
        run_id=run.run_id, provider=run.provider, status=run.status, steps=run.steps
    )


@app.post(
    "/workflows/copy-review/runs/{run_id}/cancel",
    status_code=202,
    responses={
        200: {"description": "Workflow run already cancelled"},
        404: {"description": "Workflow run not found"},
        409: {"description": "Workflow run already finished"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def cancel_copy_review_run(run_id: UUID) -> Response:
    cancellation = _background_runs.get(run_id)
    if cancellation is not None:
        cancellation.set()
        return Response(status_code=202)
    run = await get_copy_review_run(run_id)
    if run.status == "cancelled":
        return Response(status_code=200)
    raise HTTPException(status_code=409, detail="Workflow run already finished.")


@app.get(
    "/workflows/copy-review/runs/{run_id}/events",
    responses={404: {"description": "Workflow events not found"}},
    response_model_exclude_none=True,
)
async def get_copy_review_events(run_id: UUID) -> list[WorkflowStepEvent]:
    events = storage.events_after(database(), run_id)
    if not events:
        raise HTTPException(status_code=404, detail="Workflow events not found.")
    return [event for _, event in events]


async def stream_workflow_events(run_id: UUID, cursor: int) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WORKFLOW_STREAM_TIMEOUT
    while True:
        with event_bus.subscribe(run_id) as changed:
            # Observe terminal state before draining so the final event is sent.
            terminal = storage.run_is_finished(database(), run_id)
            for sequence, event in storage.events_after(database(), run_id, cursor):
                cursor = sequence
                yield (
                    f"id: {sequence}\n"
                    f"data: {event.model_dump_json(exclude_none=True)}\n\n"
                )
            remaining = deadline - loop.time()
            if terminal or remaining <= 0:
                return
            with suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), remaining)


@app.get(
    "/workflows/copy-review/runs/{run_id}/events/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}},
        404: {"description": "Workflow events not found"},
    },
)
async def get_copy_review_event_stream(
    run_id: UUID, last_event_id: Annotated[str | None, Header()] = None
) -> StreamingResponse:
    cursor = 0
    if last_event_id is not None:
        try:
            if not last_event_id.isascii() or not last_event_id.isdecimal():
                raise ValueError
            cursor = int(last_event_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="Invalid Last-Event-ID."
            ) from exc

    if not storage.events_after(database(), run_id):
        raise HTTPException(status_code=404, detail="Workflow events not found.")
    return StreamingResponse(
        stream_workflow_events(run_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
