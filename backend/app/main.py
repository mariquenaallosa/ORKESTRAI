import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agents import registered_agents
from app.copywriter import COPYWRITER_ID, CopywriterBrief, CopywriterRun
from app.ollama import OllamaError
from app.workflow import (
    WorkflowRun,
    WorkflowRunSummary,
    WorkflowStepEvent,
    run_copy_review,
)

app = FastAPI(title="ORKESTRAI", version="0.1.0a0")
logger = logging.getLogger(__name__)
RUNS_DIR = Path(__file__).resolve().parents[1] / "data" / "runs"
WORKFLOW_RUNS_DIR = RUNS_DIR.with_name("workflows")
WORKFLOW_EVENTS_DIR = RUNS_DIR.with_name("workflow-events")
WORKFLOW_STREAM_TIMEOUT = 30
WORKFLOW_STREAM_POLL_INTERVAL = 0.1
# Only the server event loop reads or updates pending cancellation flags.
_background_runs: dict[UUID, asyncio.Event] = {}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/agents")
async def list_agents() -> list[dict[str, str]]:
    return [
        {"id": agent_id, "provider": agent.provider}
        for agent_id, agent in registered_agents().items()
    ]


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
    WORKFLOW_EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    path = WORKFLOW_EVENTS_DIR / f"{event.run_id}.jsonl"
    mode = "x" if event.step == "copywriter" and event.status == "started" else "a"
    with path.open(mode, encoding="utf-8") as file:
        file.write(event.model_dump_json(exclude_none=True) + "\n")


class AcceptedWorkflowRun(BaseModel):
    run_id: UUID


async def execute_and_save_copy_review(
    brief: str, run_id: UUID, cancellation: asyncio.Event | None = None
) -> WorkflowRun:
    run = await run_copy_review(
        brief,
        run_id=run_id,
        record_event=record_workflow_event,
        cancellation=cancellation,
    )
    WORKFLOW_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {**run.model_dump(mode="json"), "brief": brief}
    artifact_path = WORKFLOW_RUNS_DIR / f"{run.run_id}.json"
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=WORKFLOW_RUNS_DIR, delete_on_close=False
    ) as file:
        json.dump(artifact, file, ensure_ascii=False)
        file.close()
        # Publish the complete file without overwriting an existing run.
        artifact_path.hardlink_to(file.name)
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


def result_failure_marker(run_id: UUID) -> Path:
    return WORKFLOW_EVENTS_DIR / f"{run_id}.result-unavailable"


async def execute_background_copy_review(brief: str, run_id: UUID) -> None:
    try:
        run = await execute_and_save_copy_review(
            brief, run_id, _background_runs.get(run_id)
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
    except OSError:
        logger.exception("Could not save workflow run %s", run_id)
        marker = result_failure_marker(run_id)
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except OSError:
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
    runs = []
    for artifact_path in sorted(WORKFLOW_RUNS_DIR.glob("*.json")):
        with artifact_path.open(encoding="utf-8") as file:
            runs.append(WorkflowRunSummary(**json.load(file)))
    return runs


@app.get(
    "/workflows/copy-review/runs/{run_id}",
    responses={
        404: {"description": "Workflow run not found"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def get_copy_review_run(run_id: UUID) -> WorkflowRun:
    artifact_path = WORKFLOW_RUNS_DIR / f"{run_id}.json"
    try:
        with artifact_path.open(encoding="utf-8") as file:
            return WorkflowRun(**json.load(file))
    except FileNotFoundError as exc:
        if result_failure_marker(run_id).is_file():
            raise HTTPException(
                status_code=500, detail="Workflow result could not be saved."
            ) from exc
        raise HTTPException(status_code=404, detail="Workflow run not found.") from exc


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
    path = WORKFLOW_EVENTS_DIR / f"{run_id}.jsonl"
    try:
        with path.open("rb") as file:
            return [
                WorkflowStepEvent(**json.loads(line))
                for line in file
                if line.endswith(b"\n")
            ]
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Workflow events not found."
        ) from exc


async def stream_workflow_events(
    path: Path, result: Path, failure: Path, cursor: int
) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WORKFLOW_STREAM_TIMEOUT
    offset = event_id = 0
    while True:
        # Observe terminal state before draining so the final append cannot be missed.
        terminal = result.is_file() or failure.is_file()
        frames = []
        with path.open("rb") as file:
            file.seek(offset)
            for line in file:
                if not line.endswith(b"\n"):
                    break
                offset += len(line)
                event_id += 1
                if event_id > cursor:
                    event = WorkflowStepEvent.model_validate_json(line)
                    frames.append(
                        f"id: {event_id}\ndata: {event.model_dump_json(exclude_none=True)}\n\n"
                    )
        for frame in frames:
            yield frame
        remaining = deadline - loop.time()
        if terminal or remaining <= 0:
            return
        await asyncio.sleep(min(remaining, WORKFLOW_STREAM_POLL_INTERVAL))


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

    path = WORKFLOW_EVENTS_DIR / f"{run_id}.jsonl"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Workflow events not found.")
    return StreamingResponse(
        stream_workflow_events(
            path,
            WORKFLOW_RUNS_DIR / f"{run_id}.json",
            result_failure_marker(run_id),
            cursor,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
