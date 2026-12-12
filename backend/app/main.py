import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response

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
RUNS_DIR = Path(__file__).resolve().parents[1] / "data" / "runs"
WORKFLOW_RUNS_DIR = RUNS_DIR.with_name("workflows")
WORKFLOW_EVENTS_DIR = RUNS_DIR.with_name("workflow-events")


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


@app.post(
    "/workflows/copy-review/runs",
    status_code=201,
    responses={502: {"model": WorkflowRun, "description": "A workflow step failed"}},
)
async def create_copy_review_run(
    request: CopywriterBrief, response: Response
) -> WorkflowRun:
    run = await run_copy_review(request.brief, record_event=record_workflow_event)
    WORKFLOW_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {**run.model_dump(mode="json"), "brief": request.brief}
    artifact_path = WORKFLOW_RUNS_DIR / f"{run.run_id}.json"
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=WORKFLOW_RUNS_DIR, delete_on_close=False
    ) as file:
        json.dump(artifact, file, ensure_ascii=False)
        file.close()
        # Publish the complete file without overwriting an existing run.
        artifact_path.hardlink_to(file.name)
    if run.status == "failed":
        response.status_code = 502
    return run


@app.get("/workflows/copy-review/runs")
async def list_copy_review_runs() -> list[WorkflowRunSummary]:
    runs = []
    for artifact_path in sorted(WORKFLOW_RUNS_DIR.glob("*.json")):
        with artifact_path.open(encoding="utf-8") as file:
            runs.append(WorkflowRunSummary(**json.load(file)))
    return runs


@app.get(
    "/workflows/copy-review/runs/{run_id}",
    responses={404: {"description": "Workflow run not found"}},
)
async def get_copy_review_run(run_id: UUID) -> WorkflowRun:
    artifact_path = WORKFLOW_RUNS_DIR / f"{run_id}.json"
    try:
        with artifact_path.open(encoding="utf-8") as file:
            return WorkflowRun(**json.load(file))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Workflow run not found.") from exc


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
