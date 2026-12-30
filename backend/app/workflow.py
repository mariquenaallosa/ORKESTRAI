import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints, model_serializer

from app.agents import registered_agents
from app.catalog import Catalog, get_catalog
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER, SIMULATED_PROVIDER
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import (
    TaskContext,
    TaskError,
    TaskResult,
    TaskSpec,
    WorkflowDefinition,
)
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router
from app.profiles import AgentProfile, profile_skills
from app.providers import Completion, ProviderError, TokenUsage, get_provider
from app.skills import SKILL_NAME_PATTERN, Skill
from app.tools import DenialReason, TextStatsOutput, ToolDenied, ToolFailed, invoke_tool

# The task a step or event belongs to: copywriter and reviewer in
# copy-review, render and verify in create-reel, or a node id in a saved
# workflow graph. "workflow" is kept for run-level events.
StepAgent = Annotated[str, StringConstraints(pattern=SKILL_NAME_PATTERN, max_length=40)]
StepStatus = Literal["completed", "failed", "skipped", "cancelled"]
RunStatus = Literal["completed", "failed", "cancelled", "interrupted"]
# "interrupted" and "resumed" are run-level events of the "workflow" step.
EventStatus = Literal["started", "progress", "retrying", "interrupted", "resumed"]
ToolEventStatus = Literal["tool_completed", "tool_denied", "tool_failed"]
FailureReason = Literal["provider_error", "render_error"]
RETRY_OR_FAILURE = ("retrying", "failed")
COPYWRITER_SYSTEM = "You are a copywriter. Return only the requested draft."
REVIEWER_SYSTEM = "Review the draft against the brief. Give concise feedback only."


class ToolUse(BaseModel):
    tool: str
    status: Literal["completed", "denied", "failed"]
    output: dict[str, int | float | str | None] | None = None
    reason: DenialReason | None = None


class WorkflowStep(BaseModel):
    agent: StepAgent
    status: StepStatus
    output: str | None = None
    # Runs saved before skills and tools existed load with empty lists.
    skills: list[str] = []
    tools: list[ToolUse] = []
    # Tokens the provider reported for this step, when it reports them.
    usage: TokenUsage | None = None

    @model_serializer(mode="wrap")
    def omit_missing_usage(self, handler):
        # Steps without token counts keep the shape they had before usage existed.
        data = handler(self)
        if data.get("usage") is None:
            data.pop("usage", None)
        return data


class WorkflowStepEvent(BaseModel):
    run_id: UUID
    step: StepAgent
    status: StepStatus | EventStatus | ToolEventStatus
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


class AgentCall(BaseModel):
    """How one workflow step calls its provider, taken from its agent profile."""

    provider: str
    skills: list[Skill]
    model: str | None = None
    instructions: str = ""
    timeout_seconds: int = 90
    max_retries: int = 0


def agent_call(
    profile: AgentProfile, skills: list[Skill], global_provider: str
) -> AgentCall:
    # ORKESTRAI_PROVIDER=ollama still switches every agent to Ollama.
    provider = (
        OLLAMA_PROVIDER if global_provider == OLLAMA_PROVIDER else profile.provider
    )
    return AgentCall(
        provider=provider,
        skills=skills,
        model=profile.model,
        instructions=profile.instructions,
        timeout_seconds=profile.limits.timeout_seconds,
        max_retries=profile.limits.max_retries,
    )


class Retry(BaseModel):
    """What a provider call reports before it tries again."""

    on_retry: Callable[[], None]
    cancelled: Callable[[], bool]


class ReviewContext(BaseModel):
    skills: list[Skill]
    stats: TextStatsOutput | None = None
    call: AgentCall | None = None
    retry: Retry | None = None


def system_prompt(base: str, skills: list[Skill], instructions: str = "") -> str:
    """Add the agent's instructions and each assigned skill's instructions."""
    sections = [base]
    if instructions.strip():
        sections.append(f"## Agent instructions\n\n{instructions.strip()}")
    sections.extend(f"## Skill: {skill.id}\n\n{skill.instructions}" for skill in skills)
    return "\n\n".join(sections)


async def call_model(
    call: AgentCall, base_system: str, prompt: str, retry: Retry | None = None
) -> Completion:
    """Call the step's provider, retrying provider errors up to max_retries.

    Only the provider call is repeated, so tools that use its output run once.
    A cancelled run does not retry.
    """
    provider = get_provider(call.provider)
    attempts_left = call.max_retries
    while True:
        try:
            return await asyncio.to_thread(
                provider.complete,
                system=system_prompt(base_system, call.skills, call.instructions),
                prompt=prompt,
                model=call.model,
                timeout=call.timeout_seconds,
            )
        except ProviderError:
            if attempts_left == 0 or retry is None or retry.cancelled():
                raise
            attempts_left -= 1
            retry.on_retry()


async def write_draft(
    call: AgentCall, brief: str, retry: Retry | None = None
) -> Completion | None:
    """Draft with a model, or return None so the registered agent drafts instead."""
    if call.provider == SIMULATED_PROVIDER:
        return None
    return await call_model(call, COPYWRITER_SYSTEM, brief, retry)


async def review_draft(
    provider: str, brief: str, draft: str, context: ReviewContext
) -> Completion | str:
    if provider == SIMULATED_PROVIDER:
        return "Sample review (not AI-generated)."
    prompt = f"Brief:\n{brief}\n\nDraft:\n{draft}"
    if context.stats is not None:
        stats = context.stats
        prompt += (
            f"\n\nDraft statistics: {stats.words} words, "
            f"{stats.characters} characters, {stats.lines} lines."
        )
    call = context.call or AgentCall(provider=provider, skills=context.skills)
    return await call_model(call, REVIEWER_SYSTEM, prompt, context.retry)


def finished_results(previous: Mapping[str, WorkflowStep]) -> dict[str, TaskResult]:
    """The engine results of a resumed run's checkpointed steps."""
    return {
        task_id: TaskResult(task_id=task_id, status=step.status, output=step.output)
        for task_id, step in previous.items()
    }


def run_provider(calls: list[AgentCall]) -> str:
    providers = {call.provider for call in calls}
    return providers.pop() if len(providers) == 1 else "mixed"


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
    previous: Mapping[str, WorkflowStep] | None = None,
    save_step: Callable[[WorkflowStep], None] | None = None,
) -> WorkflowRun:
    """Run copy-review; ``previous`` holds the checkpoints of a resumed run."""
    copywriter = registered_agents()[COPYWRITER_ID]
    previous = previous or {}
    catalog = catalog or get_catalog()
    profiles = {task.agent: catalog.profiles[task.agent] for task in COPY_REVIEW.tasks}
    skills = {
        agent: profile_skills(profile, catalog.skills)
        for agent, profile in profiles.items()
    }
    calls = {
        agent: agent_call(profile, skills[agent], copywriter.provider)
        for agent, profile in profiles.items()
    }
    tool_uses: dict[str, list[ToolUse]] = {agent: [] for agent in profiles}
    usage: dict[str, TokenUsage | None] = {}
    draft_stats: list[TextStatsOutput] = [
        TextStatsOutput.model_validate(tool.output)
        for tool in (previous["copywriter"].tools if "copywriter" in previous else [])
        if tool.tool == "text_stats" and tool.status == "completed"
    ]

    def emit(task_id: str, status: str, **details) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=task_id,
                status=status,
                timestamp=datetime.now(UTC),
                reason="provider_error" if status in RETRY_OR_FAILURE else None,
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
            completion = await write_draft(
                calls["copywriter"], context.input, retry_for("copywriter")
            )
            if completion is None:
                draft = (await copywriter.run(context.input)).draft
            else:
                draft = completion.text
                usage["copywriter"] = completion.usage
        except ProviderError as exc:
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
            review = await review_draft(
                calls["reviewer"].provider,
                context.input,
                context.outputs["copywriter"],
                ReviewContext(
                    skills=skills["reviewer"],
                    stats=draft_stats[-1] if draft_stats else None,
                    call=calls["reviewer"],
                    retry=retry_for("reviewer"),
                ),
            )
        except ProviderError as exc:
            raise TaskError from exc
        if isinstance(review, Completion):
            usage["reviewer"] = review.usage
            return review.text
        return review

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    def retry_for(task_id: str) -> Retry:
        return Retry(on_retry=lambda: emit(task_id, "retrying"), cancelled=cancelled)

    def step_of(result: TaskResult) -> WorkflowStep:
        if result.task_id in previous:
            return previous[result.task_id]
        return WorkflowStep(
            agent=result.task_id,
            status=result.status,
            output=result.output,
            # A skipped step never started, so it loaded no skills.
            skills=[]
            if result.status == "skipped"
            else list(profiles[result.task_id].skills),
            tools=tool_uses[result.task_id],
            usage=usage.get(result.task_id),
        )

    router = Router({"copywriter": write, "reviewer": review})
    results = await execute_plan(
        build_plan(COPY_REVIEW, router.agents),
        router,
        input=brief,
        on_status=emit,
        cancelled=cancelled,
        finished=finished_results(previous),
        on_result=None if save_step is None else lambda r: save_step(step_of(r)),
    )
    steps = [step_of(result) for result in results]
    return WorkflowRun(
        run_id=run_id,
        provider=run_provider(list(calls.values())),
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
