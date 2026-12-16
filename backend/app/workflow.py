import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.agents import registered_agents
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER
from app.ollama import OllamaError, generate_draft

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


async def run_copy_review(
    brief: str,
    *,
    run_id: UUID,
    record_event: Callable[[WorkflowStepEvent], None],
    cancellation: asyncio.Event | None = None,
) -> WorkflowRun:
    copywriter = registered_agents()[COPYWRITER_ID]
    steps: list[WorkflowStep] = []

    def emit(agent: StepAgent, status: StepStatus | Literal["started"]) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=agent,
                status=status,
                timestamp=datetime.now(UTC),
                reason="provider_error" if status == "failed" else None,
            )
        )

    def finish(agent: StepAgent, status: StepStatus, output: str | None = None) -> None:
        steps.append(WorkflowStep(agent=agent, status=status, output=output))
        emit(agent, status)

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    async def write_and_review() -> None:
        if cancelled():
            finish("copywriter", "skipped")
            finish("reviewer", "skipped")
            return

        emit("copywriter", "started")
        try:
            copy = await copywriter.run(brief)
        except OllamaError:
            finish("copywriter", "cancelled" if cancelled() else "failed")
            finish("reviewer", "skipped")
            return

        if cancelled():
            finish("copywriter", "cancelled")
            finish("reviewer", "skipped")
            return

        finish("copywriter", "completed", copy.draft)
        emit("reviewer", "started")
        try:
            feedback = await review_draft(copywriter.provider, brief, copy.draft)
        except OllamaError:
            finish("reviewer", "cancelled" if cancelled() else "failed")
        else:
            if cancelled():
                finish("reviewer", "cancelled")
            else:
                finish("reviewer", "completed", feedback)

    await write_and_review()
    return WorkflowRun(
        run_id=run_id,
        provider=copywriter.provider,
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
