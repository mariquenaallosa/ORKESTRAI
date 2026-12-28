import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.agents import registered_agents
from app.catalog import Catalog, get_catalog
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER
from app.ollama import OllamaError, generate_draft
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import TaskContext, TaskError, TaskSpec, WorkflowDefinition
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router
from app.profiles import profile_skills
from app.skills import Skill
from app.tools import DenialReason, TextStatsOutput, ToolDenied, ToolFailed, invoke_tool

# The task a step or event belongs to. Copy-review tasks are named after
# their agents; create-reel tasks are both run by the video producer.
StepAgent = Literal["copywriter", "reviewer", "render", "verify"]
StepStatus = Literal["completed", "failed", "skipped", "cancelled"]
RunStatus = Literal["completed", "failed", "cancelled"]
ToolEventStatus = Literal["tool_completed", "tool_denied", "tool_failed"]
FailureReason = Literal["provider_error", "render_error"]
COPYWRITER_SYSTEM = "You are a copywriter. Return only the requested draft."
REVIEWER_SYSTEM = "Review the draft against the brief. Give concise feedback only."


class ToolUse(BaseModel):
    tool: str
    status: Literal["completed", "denied", "failed"]
    output: dict[str, int | float | str] | None = None
    reason: DenialReason | None = None


class WorkflowStep(BaseModel):
    agent: StepAgent
    status: StepStatus
    output: str | None = None
    # Runs saved before skills and tools existed load with empty lists.
    skills: list[str] = []
    tools: list[ToolUse] = []


class WorkflowStepEvent(BaseModel):
    run_id: UUID
    step: StepAgent | Literal["workflow"]
    status: StepStatus | Literal["started", "progress"] | ToolEventStatus
    timestamp: datetime
    reason: FailureReason | DenialReason | None = None
    skills: list[str] | None = None
    tool: str | None = None
    # Real render progress from 0 to 1, on "progress" events only.
    progress: float | None = None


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


class ReviewContext(BaseModel):
    skills: list[Skill]
    stats: TextStatsOutput | None = None


def system_prompt(base: str, skills: list[Skill]) -> str:
    """Add each assigned skill's instructions to an agent's system prompt."""
    sections = [base]
    sections.extend(f"## Skill: {skill.id}\n\n{skill.instructions}" for skill in skills)
    return "\n\n".join(sections)


async def write_draft(provider: str, brief: str, skills: list[Skill]) -> str | None:
    """Draft with Ollama, or return None so the registered agent drafts instead."""
    if provider != OLLAMA_PROVIDER:
        return None
    return await asyncio.to_thread(
        generate_draft, brief, system=system_prompt(COPYWRITER_SYSTEM, skills)
    )


async def review_draft(
    provider: str, brief: str, draft: str, context: ReviewContext
) -> str:
    if provider == OLLAMA_PROVIDER:
        prompt = f"Brief:\n{brief}\n\nDraft:\n{draft}"
        if context.stats is not None:
            stats = context.stats
            prompt += (
                f"\n\nDraft statistics: {stats.words} words, "
                f"{stats.characters} characters, {stats.lines} lines."
            )
        return await asyncio.to_thread(
            generate_draft,
            prompt,
            system=system_prompt(REVIEWER_SYSTEM, context.skills),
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
    catalog: Catalog | None = None,
) -> WorkflowRun:
    copywriter = registered_agents()[COPYWRITER_ID]
    catalog = catalog or get_catalog()
    profiles = {task.agent: catalog.profiles[task.agent] for task in COPY_REVIEW.tasks}
    skills = {
        agent: profile_skills(profile, catalog.skills)
        for agent, profile in profiles.items()
    }
    tool_uses: dict[str, list[ToolUse]] = {agent: [] for agent in profiles}
    draft_stats: list[TextStatsOutput] = []

    def emit(task_id: str, status: str, **details) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=task_id,
                status=status,
                timestamp=datetime.now(UTC),
                reason="provider_error" if status == "failed" else None,
                skills=list(profiles[task_id].skills) if status == "started" else None,
            ).model_copy(update=details)
        )

    async def use_text_stats(agent: str, text: str) -> TextStatsOutput | None:
        try:
            output = await invoke_tool(profiles[agent], "text_stats", {"text": text})
        except ToolDenied as denial:
            tool_uses[agent].append(
                ToolUse(tool=denial.tool_id, status="denied", reason=denial.reason)
            )
            emit(agent, "tool_denied", tool=denial.tool_id, reason=denial.reason)
            return None
        except ToolFailed as failure:
            tool_uses[agent].append(ToolUse(tool=failure.tool_id, status="failed"))
            emit(agent, "tool_failed", tool=failure.tool_id)
            return None
        assert isinstance(output, TextStatsOutput)
        tool_uses[agent].append(
            ToolUse(tool="text_stats", status="completed", output=output.model_dump())
        )
        emit(agent, "tool_completed", tool="text_stats")
        return output

    async def write(context: TaskContext) -> str:
        try:
            draft = await write_draft(
                copywriter.provider, context.input, skills["copywriter"]
            )
            if draft is None:
                draft = (await copywriter.run(context.input)).draft
        except OllamaError as exc:
            raise TaskError from exc
        if cancelled():
            # The draft will be discarded, so the tool is not used.
            return draft
        stats = await use_text_stats("copywriter", draft)
        if stats is not None:
            draft_stats.append(stats)
        return draft

    async def review(context: TaskContext) -> str:
        try:
            return await review_draft(
                copywriter.provider,
                context.input,
                context.outputs["copywriter"],
                ReviewContext(
                    skills=skills["reviewer"],
                    stats=draft_stats[-1] if draft_stats else None,
                ),
            )
        except OllamaError as exc:
            raise TaskError from exc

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
        WorkflowStep(
            agent=result.task_id,
            status=result.status,
            output=result.output,
            # A skipped step never started, so it loaded no skills.
            skills=[]
            if result.status == "skipped"
            else list(profiles[result.task_id].skills),
            tools=tool_uses[result.task_id],
        )
        for result in results
    ]
    return WorkflowRun(
        run_id=run_id,
        provider=copywriter.provider,
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
