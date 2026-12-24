import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.agents import registered_agents
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER
from app.ollama import OllamaError, generate_draft
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import TaskContext, TaskError, TaskSpec, WorkflowDefinition
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router

StepAgent = Literal["copywriter", "reviewer"]
StepStatus = Literal["completed", "failed", "skipped", "cancelled"]
RunStatus = Literal["completed", "failed", "cancelled"]


class WorkflowStep(BaseModel):
    agent: StepAgent
    status: StepStatus
    output: str | None = None


class WorkflowStepEvent(BaseModel):
    run_id: UUID
    step: StepAgent | Literal["workflow"]
    status: StepStatus | Literal["started"]
    timestamp: datetime
    reason: Literal["provider_error"] | None = None


class WorkflowRun(BaseModel):
    run_id: UUID
    provider: str
    status: RunStatus
    steps: list[WorkflowStep]


class WorkflowRunSummary(BaseModel):
    run_id: UUID
    status: RunStatus
    provider: str


def workflow_status(steps: list[WorkflowStep]) -> Literal["completed", "failed"]:
    return (
        "completed" if all(step.status == "completed" for step in steps) else "failed"
    )


async def review_draft(provider: str, brief: str, draft: str) -> str:
    if provider == OLLAMA_PROVIDER:
        return await asyncio.to_thread(
            generate_draft,
            f"Brief:\n{brief}\n\nDraft:\n{draft}",
            system="Review the draft against the brief. Give concise feedback only.",
        )
    return "Sample review (not AI-generated)."


COPY_REVIEW = WorkflowDefinition(
    id="copy-review",
    tasks=(
        TaskSpec(id="copywriter", agent="copywriter"),
        TaskSpec(id="reviewer", agent="reviewer", depends_on=("copywriter",)),
    ),
)


async def run_copy_review(
    brief: str,
    *,
    run_id: UUID,
    record_event: Callable[[WorkflowStepEvent], None],
    cancellation: asyncio.Event | None = None,
) -> WorkflowRun:
    copywriter = registered_agents()[COPYWRITER_ID]

    async def write(context: TaskContext) -> str:
        try:
            return (await copywriter.run(context.input)).draft
        except OllamaError as exc:
            raise TaskError from exc

    async def review(context: TaskContext) -> str:
        try:
            return await review_draft(
                copywriter.provider, context.input, context.outputs["copywriter"]
            )
        except OllamaError as exc:
            raise TaskError from exc

    def emit(task_id: str, status: str) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=task_id,
                status=status,
                timestamp=datetime.now(UTC),
                reason="provider_error" if status == "failed" else None,
            )
        )

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    router = Router({"copywriter": write, "reviewer": review})
    results = await execute_plan(
        build_plan(COPY_REVIEW, router.agents),
        router,
        input=brief,
        on_status=emit,
        cancelled=cancelled,
    )
    steps = [
        WorkflowStep(agent=result.task_id, status=result.status, output=result.output)
        for result in results
    ]
    return WorkflowRun(
        run_id=run_id,
        provider=copywriter.provider,
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
