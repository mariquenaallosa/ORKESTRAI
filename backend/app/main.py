import asyncio
import json
import logging
import re
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import (
    BackgroundTasks,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import Engine, Row
from sqlalchemy.exc import SQLAlchemyError

from app import (
    agent_admin,
    captions,
    clients,
    providers,
    server_lock,
    social,
    storage,
    teams,
    templates,
    tools,
    workflow_defs,
)
from app import scheduler as social_scheduler
from app.agents import registered_agents
from app.catalog import get_catalog
from app.copywriter import COPYWRITER_ID, CopywriterBrief, CopywriterRun
from app.database import get_engine
from app.events import EventBus
from app.generic_workflow import GraphRun, run_graph
from app.profiles import AgentProfile, ProfileError
from app.reel import (
    CREATE_REEL,
    MEDIA_FILES,
    ReelRunSummary,
    brief_assets,
    client_brand,
    reel_summary,
    run_create_reel,
)
from app.render import PreviewRequest, ReelBrief, RenderError, render_still
from app.skills import SKILL_NAME_PATTERN, Skill, SkillIssue
from app.tools import TOOLS
from app.workflow import (
    COPY_REVIEW,
    WorkflowRun,
    WorkflowRunSummary,
    WorkflowStep,
    WorkflowStepEvent,
    run_copy_review,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Fail at startup when a provider's base URL would leave the machine.
    providers.check_configuration()
    # Fail at startup when an agent profile is invalid, assigns unknown items,
    # or is missing for an agent the workflow needs.
    profiles = get_catalog().profiles
    for task in (*COPY_REVIEW.tasks, *CREATE_REEL.tasks):
        if task.agent not in profiles:
            raise ProfileError(f"Missing agent profile: {task.agent}.")
        if profiles[task.agent].status != "active":
            raise ProfileError(f"Disabled agent profile: {task.agent}.")
    # Runs a stopped server left running wait for someone to resume them.
    for run_id in storage.interrupt_running_runs(database()):
        record_workflow_event(
            WorkflowStepEvent(
                run_id=run_id,
                step="workflow",
                status="interrupted",
                timestamp=datetime.now(UTC),
            )
        )
    # Posts a stopped server left half published fail instead of retrying.
    for post in social_scheduler.recover_interrupted(database()):
        event_bus.notify(post.post_id)
    publishing = asyncio.create_task(
        social_scheduler.run_forever(database, event_bus.notify)
    )
    # Tells a backup restore that this server is running.
    with server_lock.shared(DATABASE_PATH.parent):
        try:
            yield
        finally:
            publishing.cancel()
            with suppress(asyncio.CancelledError):
                await publishing


app = FastAPI(title="ORKESTRAI", version="0.1.0a0", lifespan=lifespan)
logger = logging.getLogger(__name__)
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
RUNS_DIR = DATA_DIR / "runs"
DATABASE_PATH = DATA_DIR / "orkestrai.db"
WORKFLOW_STREAM_TIMEOUT = 30
SOCIAL_STREAM_TIMEOUT = 30
# Renders are CPU heavy, so only one runs at a time.
MAX_CONCURRENT_RENDERS = 1
event_bus = EventBus()
# Only the server event loop reads or updates pending cancellation flags.
_background_runs: dict[UUID, asyncio.Event] = {}
# The workflow each pending background run belongs to, so a run can only be
# cancelled through its own workflow's URL.
_run_workflows: dict[UUID, str] = {}
# Create-reel runs that are rendering or waiting to render.
_active_renders: set[UUID] = set()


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


class ProviderInfo(BaseModel):
    id: str
    base_url: str | None


class ModelList(BaseModel):
    models: list[str]


@app.get("/providers")
def list_providers() -> list[ProviderInfo]:
    return [
        ProviderInfo(
            id=provider_id,
            base_url=providers.MODEL_PROVIDERS[provider_id].base_url()
            if provider_id in providers.MODEL_PROVIDERS
            else None,
        )
        for provider_id in providers.PROVIDER_IDS
    ]


@app.get(
    "/providers/{provider_id}/models",
    responses={
        404: {"description": "Provider not found"},
        422: {"description": "Provider base URL is not loopback"},
        502: {"description": "The provider did not list its models"},
    },
)
def list_provider_models(provider_id: str) -> ModelList:
    if provider_id == providers.SIMULATED:
        return ModelList(models=[])
    provider = providers.MODEL_PROVIDERS.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="Provider not found.")
    try:
        return ModelList(
            models=provider.list_models(timeout=providers.LIST_MODELS_TIMEOUT_SECONDS)
        )
    except providers.ProviderNotConfigured as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except providers.ProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"The {provider_id} server did not list its models.",
        ) from exc


@app.get("/agent-profiles")
async def list_agent_profiles() -> list[AgentProfile]:
    return list(get_catalog().profiles.values())


AGENT_NOT_FOUND = {404: {"description": "Agent not found"}}


@app.get("/workflow-agents")
def list_workflow_agents() -> dict[str, list[str]]:
    return agent_admin.workflow_agents()


def agent_errors(action):
    """Run an agent admin action, turning its errors into HTTP responses."""
    try:
        return action()
    except agent_admin.AgentNotFound as exc:
        raise HTTPException(status_code=404, detail="Agent not found.") from exc
    except agent_admin.AgentExists as exc:
        raise HTTPException(status_code=409, detail="Agent already exists.") from exc
    except agent_admin.AgentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except agent_admin.AgentInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProfileError as exc:
        logger.exception("Agent profile files could not be used")
        raise HTTPException(
            status_code=500, detail="The agent profile files could not be used."
        ) from exc


@app.get("/agent-profiles/{agent_id}", responses=AGENT_NOT_FOUND)
def get_agent_profile(agent_id: str) -> AgentProfile:
    return agent_errors(lambda: agent_admin.get_agent(agent_id))


@app.post("/agent-profiles", status_code=201)
def create_agent_profile(request: AgentProfile) -> AgentProfile:
    return agent_errors(lambda: agent_admin.create_agent(request))


@app.put("/agent-profiles/{agent_id}", responses=AGENT_NOT_FOUND)
def update_agent_profile(agent_id: str, request: AgentProfile) -> AgentProfile:
    return agent_errors(lambda: agent_admin.update_agent(agent_id, request))


@app.post(
    "/agent-profiles/{agent_id}/duplicate", status_code=201, responses=AGENT_NOT_FOUND
)
def duplicate_agent_profile(
    agent_id: str, request: agent_admin.DuplicateRequest
) -> AgentProfile:
    return agent_errors(lambda: agent_admin.duplicate_agent(agent_id, request))


@app.get("/agent-profiles/{agent_id}/versions", responses=AGENT_NOT_FOUND)
def list_agent_versions(agent_id: str) -> list[AgentProfile]:
    return agent_errors(lambda: agent_admin.list_versions(agent_id))


# --- workflow definitions ----------------------------------------------------

WORKFLOW_NOT_FOUND = {404: {"description": "Workflow not found"}}
WorkflowGraph = workflow_defs.WorkflowGraph


def workflow_errors(action):
    """Run a workflow definition action, turning its errors into HTTP responses."""
    try:
        return action()
    except workflow_defs.WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="Workflow not found.") from exc
    except workflow_defs.WorkflowExists as exc:
        raise HTTPException(status_code=409, detail="Workflow already exists.") from exc
    except workflow_defs.WorkflowConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except workflow_defs.WorkflowInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (workflow_defs.WorkflowFileError, ProfileError) as exc:
        logger.exception("Workflow files could not be used")
        raise HTTPException(
            status_code=500, detail="The workflow files could not be used."
        ) from exc


@app.post("/workflows/validate")
def validate_workflow(request: WorkflowGraph) -> workflow_defs.Validation:
    return workflow_defs.validate(request)


@app.get("/workflow-definitions")
def list_workflow_definitions() -> workflow_defs.WorkflowList:
    return workflow_errors(workflow_defs.list_workflows)


@app.get("/workflow-definitions/{workflow_id}", responses=WORKFLOW_NOT_FOUND)
def get_workflow_definition(workflow_id: str) -> WorkflowGraph:
    builtin = workflow_defs.builtin_graphs().get(workflow_id)
    if builtin is not None:
        return builtin
    return workflow_errors(lambda: workflow_defs.get_workflow(workflow_id))


@app.post("/workflow-definitions", status_code=201)
def create_workflow_definition(request: WorkflowGraph) -> WorkflowGraph:
    return workflow_errors(lambda: workflow_defs.create_workflow(request))


@app.put("/workflow-definitions/{workflow_id}", responses=WORKFLOW_NOT_FOUND)
def update_workflow_definition(
    workflow_id: str, request: WorkflowGraph
) -> WorkflowGraph:
    return workflow_errors(lambda: workflow_defs.update_workflow(workflow_id, request))


@app.post(
    "/workflow-definitions/{workflow_id}/duplicate",
    status_code=201,
    responses=WORKFLOW_NOT_FOUND,
)
def duplicate_workflow_definition(
    workflow_id: str, request: workflow_defs.DuplicateWorkflow
) -> WorkflowGraph:
    return workflow_errors(
        lambda: workflow_defs.duplicate_workflow(workflow_id, request)
    )


@app.get("/workflow-definitions/{workflow_id}/versions", responses=WORKFLOW_NOT_FOUND)
def list_workflow_versions(workflow_id: str) -> list[WorkflowGraph]:
    return workflow_errors(lambda: workflow_defs.list_versions(workflow_id))


# --- teams -------------------------------------------------------------------

TEAM_NOT_FOUND = {404: {"description": "Team not found"}}


def team_errors(action):
    """Run a team action, turning its errors into HTTP responses."""
    try:
        return action()
    except teams.TeamNotFound as exc:
        raise HTTPException(status_code=404, detail="Team not found.") from exc
    except teams.TeamExists as exc:
        raise HTTPException(status_code=409, detail="Team already exists.") from exc
    except teams.TeamInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except teams.TeamFileError as exc:
        logger.exception("Team files could not be used")
        raise HTTPException(
            status_code=500, detail="The team files could not be used."
        ) from exc


@app.get("/teams")
def list_teams() -> teams.TeamList:
    return teams.list_teams()


@app.get("/teams/{team_id}", responses=TEAM_NOT_FOUND)
def get_team(team_id: str) -> teams.Team:
    return team_errors(lambda: teams.get_team(team_id))


@app.post("/teams", status_code=201)
def create_team(request: teams.Team) -> teams.Team:
    return team_errors(lambda: teams.create_team(request))


@app.put("/teams/{team_id}", responses=TEAM_NOT_FOUND)
def update_team(team_id: str, request: teams.Team) -> teams.Team:
    return team_errors(lambda: teams.update_team(team_id, request))


# --- clients -----------------------------------------------------------------

CLIENT_NOT_FOUND = {404: {"description": "Client not found"}}


def client_or_404(client_id: str) -> clients.Client:
    try:
        return clients.get_client(client_id)
    except clients.ClientNotFound as exc:
        raise HTTPException(status_code=404, detail="Client not found.") from exc


@app.get("/clients")
def list_clients() -> clients.ClientList:
    return clients.list_clients()


@app.get("/clients/{client_id}", responses=CLIENT_NOT_FOUND)
def get_client(client_id: str) -> clients.Client:
    return client_or_404(client_id)


@app.post(
    "/clients",
    status_code=201,
    responses={409: {"description": "Client already exists"}},
)
def create_client(request: clients.Client) -> clients.Client:
    try:
        return clients.create_client(request)
    except clients.ClientExists as exc:
        raise HTTPException(status_code=409, detail="Client already exists.") from exc
    except clients.ClientNotFound as exc:
        raise HTTPException(status_code=422, detail="Invalid client id.") from exc


@app.put(
    "/clients/{client_id}",
    responses={**CLIENT_NOT_FOUND, 422: {"description": "Invalid client"}},
)
def update_client(client_id: str, request: clients.Client) -> clients.Client:
    if request.id != client_id:
        raise HTTPException(status_code=422, detail="The client id cannot change.")
    try:
        return clients.update_client(request)
    except clients.ClientNotFound as exc:
        raise HTTPException(status_code=404, detail="Client not found.") from exc


@app.get("/clients/{client_id}/assets", responses=CLIENT_NOT_FOUND)
def list_client_assets(client_id: str) -> list[clients.Asset]:
    client_or_404(client_id)
    return clients.list_assets(client_id)


@app.post(
    "/clients/{client_id}/assets/{kind}",
    status_code=201,
    responses={
        **CLIENT_NOT_FOUND,
        409: {"description": "Asset already exists"},
        413: {"description": "Asset too large"},
        422: {"description": "Asset rejected"},
    },
)
def upload_client_asset(client_id: str, kind: str, file: UploadFile) -> clients.Asset:
    client_or_404(client_id)
    if kind not in clients.ASSET_KINDS:
        raise HTTPException(status_code=404, detail="Unknown asset kind.")
    try:
        return clients.save_asset(client_id, kind, file.filename or "", file.file)
    except clients.AssetRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except clients.AssetExists as exc:
        raise HTTPException(
            status_code=409, detail="An asset with that name already exists."
        ) from exc
    except clients.AssetTooLarge as exc:
        raise HTTPException(status_code=413, detail="The asset is too large.") from exc


@app.post(f"/agents/{COPYWRITER_ID}/runs", status_code=201)
async def create_copywriter_run(request: CopywriterBrief) -> CopywriterRun:
    try:
        run = await registered_agents()[COPYWRITER_ID].run(request.brief)
    except providers.ProviderError as exc:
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


def checkpoint_saver(run_id: UUID) -> Callable[[WorkflowStep], None]:
    return lambda step: storage.save_checkpoint(database(), run_id, step)


async def execute_and_save_copy_review(
    brief: str,
    run_id: UUID,
    cancellation: asyncio.Event | None = None,
    previous: dict[str, WorkflowStep] | None = None,
) -> WorkflowRun:
    """Run copy-review; a resumed run passes its checkpoints as ``previous``."""
    if previous is None:
        storage.create_run(
            database(), run_id=run_id, workflow_id=COPY_REVIEW.id, brief=brief
        )
    run = await run_copy_review(
        brief,
        run_id=run_id,
        record_event=record_workflow_event,
        cancellation=cancellation,
        previous=previous,
        save_step=checkpoint_saver(run_id),
    )
    save_finished_run(run)
    return run


def save_finished_run(run: WorkflowRun) -> None:
    run_id = run.run_id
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
    await run_in_background(
        run_id,
        execute_and_save_copy_review(brief, run_id, _background_runs.get(run_id)),
    )


async def run_in_background(run_id: UUID, execution: Awaitable[WorkflowRun]) -> None:
    try:
        await execution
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
        _run_workflows.pop(run_id, None)


@app.post("/workflows/copy-review/runs/background", status_code=202)
async def start_copy_review_run(
    request: CopywriterBrief, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    run_id = uuid4()
    _background_runs[run_id] = asyncio.Event()
    _run_workflows[run_id] = COPY_REVIEW.id
    background_tasks.add_task(execute_background_copy_review, request.brief, run_id)
    return AcceptedWorkflowRun(run_id=run_id)


@app.get("/workflows/copy-review/runs")
async def list_copy_review_runs() -> list[WorkflowRunSummary]:
    return [
        WorkflowRunSummary(run_id=run.run_id, status=run.status, provider=run.provider)
        for run in storage.list_finished_runs(database(), COPY_REVIEW.id)
    ]


@app.get(
    "/workflows/copy-review/runs/{run_id}",
    responses={
        404: {"description": "Workflow run not found"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def get_copy_review_run(run_id: UUID) -> WorkflowRun:
    return finished_run(COPY_REVIEW.id, run_id)


def workflow_run(workflow_id: str, run_id: UUID) -> Row | None:
    """Return the stored run only when it belongs to the workflow."""
    run = storage.get_run(database(), run_id)
    return run if run is not None and run.workflow_id == workflow_id else None


def finished_run(workflow_id: str, run_id: UUID) -> WorkflowRun:
    run = workflow_run(workflow_id, run_id)
    if run is None or run.status == "running":
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    if run.status == "result_unavailable":
        raise HTTPException(
            status_code=500, detail="Workflow result could not be saved."
        )
    if run.status == "interrupted":
        # Only the checkpointed steps exist; the provider is known at the end.
        return WorkflowRun(
            run_id=run.run_id,
            provider=run.provider or "unknown",
            status=run.status,
            steps=list(storage.checkpoints(database(), run_id).values()),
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
    return cancel_run(COPY_REVIEW.id, run_id)


def cancel_run(workflow_id: str, run_id: UUID) -> Response:
    cancellation = _background_runs.get(run_id)
    if cancellation is not None and _run_workflows.get(run_id) == workflow_id:
        cancellation.set()
        return Response(status_code=202)
    run = finished_run(workflow_id, run_id)
    if run.status == "cancelled":
        return Response(status_code=200)
    raise HTTPException(status_code=409, detail="Workflow run already finished.")


RESUME_RESPONSES = {
    404: {"description": "Workflow run not found"},
    409: {"description": "Workflow run is not interrupted"},
}


def claim_interrupted_run(workflow_id: str, run_id: UUID) -> Row:
    """Move an interrupted run of this workflow back to running, or fail."""
    run = workflow_run(workflow_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    if not storage.claim_resume(database(), run_id):
        raise HTTPException(
            status_code=409, detail="Only interrupted runs can be resumed."
        )
    record_workflow_event(
        WorkflowStepEvent(
            run_id=run_id,
            step="workflow",
            status="resumed",
            timestamp=datetime.now(UTC),
        )
    )
    _background_runs[run_id] = asyncio.Event()
    _run_workflows[run_id] = workflow_id
    return run


@app.post(
    "/workflows/copy-review/runs/{run_id}/resume",
    status_code=202,
    responses=RESUME_RESPONSES,
)
async def resume_copy_review_run(
    run_id: UUID, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    run = claim_interrupted_run(COPY_REVIEW.id, run_id)
    previous = storage.resumable_checkpoints(database(), run_id)
    background_tasks.add_task(
        run_in_background,
        run_id,
        execute_and_save_copy_review(
            run.brief, run_id, _background_runs[run_id], previous
        ),
    )
    return AcceptedWorkflowRun(run_id=run_id)


@app.get(
    "/workflows/copy-review/runs/{run_id}/events",
    responses={404: {"description": "Workflow events not found"}},
    response_model_exclude_none=True,
)
async def get_copy_review_events(run_id: UUID) -> list[WorkflowStepEvent]:
    return run_events(COPY_REVIEW.id, run_id)


def run_events(workflow_id: str, run_id: UUID) -> list[WorkflowStepEvent]:
    events = storage.events_after(database(), run_id)
    if not events or workflow_run(workflow_id, run_id) is None:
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
    return event_stream(COPY_REVIEW.id, run_id, last_event_id)


def event_stream(
    workflow_id: str, run_id: UUID, last_event_id: str | None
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

    if (
        not storage.events_after(database(), run_id)
        or workflow_run(workflow_id, run_id) is None
    ):
        raise HTTPException(status_code=404, detail="Workflow events not found.")
    return StreamingResponse(
        stream_workflow_events(run_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


# --- create-reel -------------------------------------------------------------


@app.post(
    "/creative/preview",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}},
        **CLIENT_NOT_FOUND,
        409: {"description": "A render is already running"},
        422: {"description": "Invalid brief or missing asset"},
        502: {"description": "The preview could not be rendered"},
    },
)
async def preview_frame(request: PreviewRequest) -> Response:
    brief = request.brief
    client = client_or_404(brief.client_id)
    try:
        public_files = brief_assets(brief)
    except clients.AssetRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # A preview runs the same browser as a render, so it takes the same slot.
    if len(_active_renders) >= MAX_CONCURRENT_RENDERS:
        raise HTTPException(status_code=409, detail="A render is already running.")
    preview_id = uuid4()
    _active_renders.add(preview_id)
    try:
        with tempfile.TemporaryDirectory(prefix="orkestrai-preview-") as folder:
            output = Path(folder) / "preview.png"
            await render_still(
                brief,
                client_brand(client),
                output,
                format_id=request.format_id,
                frame=request.frame,
                public_files=public_files,
            )
            content = output.read_bytes()
    except RenderError as exc:
        raise HTTPException(
            status_code=502, detail="The preview could not be rendered."
        ) from exc
    finally:
        _active_renders.discard(preview_id)
    return Response(content=content, media_type="image/png")


@app.get("/creative/templates")
async def get_creative_templates() -> templates.TemplateCatalog:
    return templates.catalog()


@app.post(
    "/creative/captions/parse",
    responses={422: {"description": "Invalid subtitle file"}},
)
async def parse_caption_file(file: UploadFile) -> captions.CaptionList:
    if not (file.filename or "").lower().endswith(".srt"):
        raise HTTPException(status_code=422, detail="Upload a .srt subtitle file.")
    content = await file.read(captions.MAX_SRT_BYTES + 1)
    if len(content) > captions.MAX_SRT_BYTES:
        raise HTTPException(
            status_code=422, detail="The subtitle file is larger than 100 KB."
        )
    try:
        return captions.CaptionList(
            captions=captions.parse_srt(content.decode("utf-8"))
        )
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422, detail="The subtitle file must be UTF-8 text."
        ) from exc
    except captions.CaptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


REELS = f"/workflows/{CREATE_REEL.id}/runs"


ClientQuery = Annotated[clients.ClientId, Query()]


async def execute_and_save_reel(
    brief: ReelBrief,
    client: clients.Client,
    run_id: UUID,
    cancellation: asyncio.Event | None = None,
) -> WorkflowRun:
    storage.create_run(
        database(),
        run_id=run_id,
        workflow_id=CREATE_REEL.id,
        brief=brief.stored(),
        client_id=client.id,
    )
    run = await run_create_reel(
        brief,
        client=client,
        run_id=run_id,
        output_dir=tools.production_dir(client.id, run_id),
        record_event=record_workflow_event,
        cancellation=cancellation,
    )
    save_finished_run(run)
    return run


async def execute_background_reel(
    brief: ReelBrief, client: clients.Client, run_id: UUID
) -> None:
    try:
        await run_in_background(
            run_id,
            execute_and_save_reel(brief, client, run_id, _background_runs.get(run_id)),
        )
    finally:
        _active_renders.discard(run_id)


@app.post(
    f"{REELS}/background",
    status_code=202,
    responses={
        **CLIENT_NOT_FOUND,
        409: {"description": "A render is already running"},
    },
)
async def start_reel_run(
    request: ReelBrief, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    client = client_or_404(request.client_id)
    try:
        brief_assets(request)
    except clients.AssetRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(_active_renders) >= MAX_CONCURRENT_RENDERS:
        raise HTTPException(status_code=409, detail="A render is already running.")
    run_id = uuid4()
    _active_renders.add(run_id)
    _background_runs[run_id] = asyncio.Event()
    _run_workflows[run_id] = CREATE_REEL.id
    background_tasks.add_task(execute_background_reel, request, client, run_id)
    return AcceptedWorkflowRun(run_id=run_id)


@app.get(REELS)
async def list_reel_runs(client_id: ClientQuery) -> list[ReelRunSummary]:
    # Reels are listed per client only, so no client sees another's runs.
    return [
        reel_summary(run.run_id, run.status, run.provider, run.brief)
        for run in storage.list_finished_runs(database(), CREATE_REEL.id, client_id)
    ]


@app.get(
    REELS + "/{run_id}",
    responses={
        404: {"description": "Workflow run not found"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def get_reel_run(run_id: UUID) -> WorkflowRun:
    return finished_run(CREATE_REEL.id, run_id)


@app.post(
    REELS + "/{run_id}/cancel",
    status_code=202,
    responses={
        200: {"description": "Workflow run already cancelled"},
        404: {"description": "Workflow run not found"},
        409: {"description": "Workflow run already finished"},
    },
)
async def cancel_reel_run(run_id: UUID) -> Response:
    return cancel_run(CREATE_REEL.id, run_id)


@app.get(
    REELS + "/{run_id}/events",
    responses={404: {"description": "Workflow events not found"}},
    response_model_exclude_none=True,
)
async def get_reel_events(run_id: UUID) -> list[WorkflowStepEvent]:
    return run_events(CREATE_REEL.id, run_id)


@app.get(
    REELS + "/{run_id}/events/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}},
        404: {"description": "Workflow events not found"},
    },
)
async def get_reel_event_stream(
    run_id: UUID, last_event_id: Annotated[str | None, Header()] = None
) -> StreamingResponse:
    return event_stream(CREATE_REEL.id, run_id, last_event_id)


@app.get(
    REELS + "/{run_id}/files/{name}",
    response_class=FileResponse,
    responses={
        200: {"content": {"video/mp4": {}, "image/jpeg": {}}},
        404: {"description": "File not found"},
    },
)
async def get_reel_file(
    run_id: UUID, name: str, client_id: ClientQuery
) -> FileResponse:
    # Only known file names are served; the name never becomes a free path.
    media_type = MEDIA_FILES.get(name)
    run = workflow_run(CREATE_REEL.id, run_id)
    # A run's files are served only to its own client, from its own folder.
    # Files of a running render may be incomplete, so they are not served yet.
    if (
        media_type is None
        or run is None
        or run.client_id != client_id
        or run.status == "running"
    ):
        raise HTTPException(status_code=404, detail="File not found.")
    folder = tools.production_dir(client_id, run_id)
    path = folder / name
    # A symlinked client, run, or file could point at another client's files.
    if (
        folder.parent.is_symlink()
        or folder.is_symlink()
        or path.is_symlink()
        or not path.is_file()
    ):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(path, media_type=media_type)


# --- saved workflow graphs ---------------------------------------------------
# These routes come after the built-in ones, so /workflows/copy-review/... and
# /workflows/create-reel/... keep their own handlers.

GRAPH_RUNS = "/workflows/{workflow_id}/runs"


def saved_workflow_id(workflow_id: str) -> str:
    """Accept only ids of saved graphs; built-in and invalid ids are not found."""
    if (
        not re.fullmatch(SKILL_NAME_PATTERN, workflow_id)
        or len(workflow_id) > 40
        or workflow_id in workflow_defs.RESERVED_IDS
    ):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return workflow_id


async def execute_and_save_graph(
    graph: workflow_defs.WorkflowGraph,
    brief: str,
    run_id: UUID,
    cancellation: asyncio.Event | None = None,
    previous: dict[str, WorkflowStep] | None = None,
) -> WorkflowRun:
    run = await run_graph(
        graph,
        brief,
        run_id=run_id,
        record_event=record_workflow_event,
        cancellation=cancellation,
        previous=previous,
        save_step=checkpoint_saver(run_id),
    )
    save_finished_run(run)
    return run


async def execute_background_graph(
    graph: workflow_defs.WorkflowGraph, brief: str, run_id: UUID
) -> None:
    await run_in_background(
        run_id,
        execute_and_save_graph(graph, brief, run_id, _background_runs.get(run_id)),
    )


@app.post(
    GRAPH_RUNS + "/background",
    status_code=202,
    responses={**WORKFLOW_NOT_FOUND, 422: {"description": "Invalid workflow"}},
)
async def start_graph_run(
    workflow_id: str, request: CopywriterBrief, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    saved_workflow_id(workflow_id)
    # The graph is read and checked once; the run keeps this version even if
    # the workflow is edited while it runs.
    graph = workflow_errors(lambda: workflow_defs.get_workflow(workflow_id))
    errors = workflow_defs.validation_errors(graph)
    if errors:
        raise HTTPException(
            status_code=422, detail="Invalid workflow: " + " ".join(errors)
        )
    run_id = uuid4()
    storage.create_run(
        database(),
        run_id=run_id,
        workflow_id=workflow_id,
        brief=request.brief,
        workflow_version=graph.version,
    )
    _background_runs[run_id] = asyncio.Event()
    _run_workflows[run_id] = workflow_id
    background_tasks.add_task(execute_background_graph, graph, request.brief, run_id)
    return AcceptedWorkflowRun(run_id=run_id)


def graph_version(workflow_id: str, version: int | None) -> workflow_defs.WorkflowGraph:
    """The saved graph as it was at a version, for resuming a run on it."""
    current = workflow_errors(lambda: workflow_defs.get_workflow(workflow_id))
    if version is None or current.version == version:
        return current
    for graph in workflow_errors(lambda: workflow_defs.list_versions(workflow_id)):
        if graph.version == version:
            return graph
    raise HTTPException(
        status_code=409,
        detail="The workflow version this run started with is no longer available.",
    )


@app.post(GRAPH_RUNS + "/{run_id}/resume", status_code=202, responses=RESUME_RESPONSES)
async def resume_graph_run(
    workflow_id: str, run_id: UUID, background_tasks: BackgroundTasks
) -> AcceptedWorkflowRun:
    saved_workflow_id(workflow_id)
    row = workflow_run(workflow_id, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    # Find the graph before claiming, so a missing version leaves the run
    # interrupted.
    graph = graph_version(workflow_id, row.workflow_version)
    run = claim_interrupted_run(workflow_id, run_id)
    previous = storage.resumable_checkpoints(database(), run_id)
    background_tasks.add_task(
        run_in_background,
        run_id,
        execute_and_save_graph(
            graph, run.brief, run_id, _background_runs[run_id], previous
        ),
    )
    return AcceptedWorkflowRun(run_id=run_id)


@app.get(GRAPH_RUNS, responses=WORKFLOW_NOT_FOUND)
async def list_graph_runs(workflow_id: str) -> list[WorkflowRunSummary]:
    saved_workflow_id(workflow_id)
    return [
        WorkflowRunSummary(run_id=run.run_id, status=run.status, provider=run.provider)
        for run in storage.list_finished_runs(database(), workflow_id)
    ]


@app.get(
    GRAPH_RUNS + "/{run_id}",
    responses={
        404: {"description": "Workflow run not found"},
        500: {"description": "Workflow result could not be saved"},
    },
)
async def get_graph_run(workflow_id: str, run_id: UUID) -> GraphRun:
    run = finished_run(saved_workflow_id(workflow_id), run_id)
    row = workflow_run(workflow_id, run_id)
    return GraphRun(
        **run.model_dump(), workflow_version=row.workflow_version if row else None
    )


@app.post(
    GRAPH_RUNS + "/{run_id}/cancel",
    status_code=202,
    responses={
        200: {"description": "Workflow run already cancelled"},
        404: {"description": "Workflow run not found"},
        409: {"description": "Workflow run already finished"},
    },
)
async def cancel_graph_run(workflow_id: str, run_id: UUID) -> Response:
    return cancel_run(saved_workflow_id(workflow_id), run_id)


@app.get(
    GRAPH_RUNS + "/{run_id}/events",
    responses={404: {"description": "Workflow events not found"}},
    response_model_exclude_none=True,
)
async def get_graph_events(workflow_id: str, run_id: UUID) -> list[WorkflowStepEvent]:
    return run_events(saved_workflow_id(workflow_id), run_id)


@app.get(
    GRAPH_RUNS + "/{run_id}/events/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}},
        404: {"description": "Workflow events not found"},
    },
)
async def get_graph_event_stream(
    workflow_id: str,
    run_id: UUID,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    return event_stream(saved_workflow_id(workflow_id), run_id, last_event_id)


# --- social posts ------------------------------------------------------------

POST_NOT_FOUND = {404: {"description": "Post or client not found"}}


def social_call[T](action: Callable[[], T]) -> T:
    try:
        result = action()
    except clients.ClientNotFound as exc:
        raise HTTPException(status_code=404, detail="Client not found.") from exc
    except social.PostNotFound as exc:
        raise HTTPException(status_code=404, detail="Post not found.") from exc
    except social.PostInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except social.PostConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(result, social.Post):
        event_bus.notify(result.post_id)
    return result


@app.post("/social/posts", status_code=201, responses=POST_NOT_FOUND)
def create_social_post(request: social.PostInput) -> social.Post:
    return social_call(lambda: social.create_post(database(), request))


@app.get("/social/posts", responses=CLIENT_NOT_FOUND)
def list_social_posts(
    client_id: clients.ClientId,
    network: str | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
) -> list[social.Post]:
    client_or_404(client_id)
    return social.list_posts(
        database(), client_id, network=network, start=start, end=end
    )


@app.get("/social/posts/{post_id}", responses=POST_NOT_FOUND)
def get_social_post(post_id: UUID) -> social.Post:
    return social_call(lambda: social.get_post(database(), post_id))


@app.put("/social/posts/{post_id}", responses=POST_NOT_FOUND)
def edit_social_post(post_id: UUID, request: social.PostEdit) -> social.Post:
    return social_call(lambda: social.edit_post(database(), post_id, request))


@app.post("/social/posts/{post_id}/submit", responses=POST_NOT_FOUND)
def submit_social_post(post_id: UUID) -> social.Post:
    return social_call(lambda: social.submit_post(database(), post_id))


@app.post("/social/posts/{post_id}/approve", responses=POST_NOT_FOUND)
def approve_social_post(post_id: UUID, request: social.Approval) -> social.Post:
    return social_call(lambda: social.approve_post(database(), post_id, request))


@app.post("/social/posts/{post_id}/reject", responses=POST_NOT_FOUND)
def reject_social_post(post_id: UUID, request: social.Rejection) -> social.Post:
    return social_call(lambda: social.reject_post(database(), post_id, request))


@app.post("/social/posts/{post_id}/cancel", responses=POST_NOT_FOUND)
def cancel_social_post(post_id: UUID, request: social.Cancellation) -> social.Post:
    return social_call(lambda: social.cancel_post(database(), post_id))


@app.get("/social/posts/{post_id}/history", responses=POST_NOT_FOUND)
def social_post_history(post_id: UUID) -> list[social.PostEvent]:
    return social_call(lambda: social.history(database(), post_id))


async def stream_post_events(post_id: UUID, cursor: int) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + SOCIAL_STREAM_TIMEOUT
    while True:
        with event_bus.subscribe(post_id) as changed:
            for event in social.history(database(), post_id, cursor):
                cursor = event.sequence
                yield f"id: {event.sequence}\ndata: {event.model_dump_json()}\n\n"
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            with suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), remaining)


@app.get(
    "/social/posts/{post_id}/history/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, **POST_NOT_FOUND},
)
async def stream_social_post_history(
    post_id: UUID, last_event_id: Annotated[str | None, Header()] = None
) -> StreamingResponse:
    cursor = 0
    if last_event_id is not None:
        if not last_event_id.isascii() or not last_event_id.isdecimal():
            raise HTTPException(status_code=422, detail="Invalid Last-Event-ID.")
        cursor = int(last_event_id)
    social_call(lambda: social.get_post(database(), post_id))
    return StreamingResponse(
        stream_post_events(post_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
