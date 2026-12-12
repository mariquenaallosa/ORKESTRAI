import asyncio
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents import registered_agents
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER
from app.ollama import OllamaError, generate_draft


class WorkflowStep(BaseModel):
    agent: Literal["copywriter", "reviewer"]
    status: Literal["completed", "failed", "skipped"]
    output: str | None = None


class WorkflowRun(BaseModel):
    run_id: UUID
    provider: str
    status: Literal["completed", "failed"]
    steps: list[WorkflowStep]


class WorkflowRunSummary(BaseModel):
    run_id: UUID
    status: Literal["completed", "failed"]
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


async def run_copy_review(brief: str) -> WorkflowRun:
    copywriter = registered_agents()[COPYWRITER_ID]
    steps: list[WorkflowStep] = []

    try:
        copy = await copywriter.run(brief)
    except OllamaError:
        steps.extend(
            [
                WorkflowStep(agent="copywriter", status="failed"),
                WorkflowStep(agent="reviewer", status="skipped"),
            ]
        )
    else:
        steps.append(
            WorkflowStep(agent="copywriter", status="completed", output=copy.draft)
        )
        try:
            feedback = await review_draft(copywriter.provider, brief, copy.draft)
        except OllamaError:
            steps.append(WorkflowStep(agent="reviewer", status="failed"))
        else:
            steps.append(
                WorkflowStep(agent="reviewer", status="completed", output=feedback)
            )

    return WorkflowRun(
        run_id=uuid4(),
        provider=copywriter.provider,
        status=workflow_status(steps),
        steps=steps,
    )
