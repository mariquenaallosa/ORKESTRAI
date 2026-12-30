import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints, model_serializer

from app.agents import registered_agents
from app.catalog import Catalog, get_catalog
from app.copywriter import COPYWRITER_ID, OLLAMA_PROVIDER, SIMULATED_PROVIDER
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import TaskContext, TaskError, TaskSpec, WorkflowDefinition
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
RunStatus = Literal["completed", "failed", "cancelled"]
ToolEventStatus = Literal["tool_completed", "tool_denied", "tool_failed"]
FailureReason = Literal["provider_error", "render_error"]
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


class AgentCall(BaseModel):
    """How one workflow step calls its provider, taken from its agent profile."""

    provider: str
    skills: list[Skill]
    model: str | None = None
    instructions: str = ""
    timeout_seconds: int = 90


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
    )


class ReviewContext(BaseModel):
    skills: list[Skill]
    stats: TextStatsOutput | None = None
    call: AgentCall | None = None


def system_prompt(base: str, skills: list[Skill], instructions: str = "") -> str:
    """Add the agent's instructions and each assigned skill's instructions."""
    sections = [base]
    if instructions.strip():
        sections.append(f"## Agent instructions\n\n{instructions.strip()}")
    sections.extend(f"## Skill: {skill.id}\n\n{skill.instructions}" for skill in skills)
    return "\n\n".join(sections)


async def call_model(call: AgentCall, base_system: str, prompt: str) -> Completion:
    provider = get_provider(call.provider)
    return await asyncio.to_thread(
        provider.complete,
        system=system_prompt(base_system, call.skills, call.instructions),
        prompt=prompt,
        model=call.model,
        timeout=call.timeout_seconds,
    )


async def write_draft(call: AgentCall, brief: str) -> Completion | None:
    """Draft with a model, or return None so the registered agent drafts instead."""
    if call.provider == SIMULATED_PROVIDER:
        return None
    return await call_model(call, COPYWRITER_SYSTEM, brief)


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
    return await call_model(call, REVIEWER_SYSTEM, prompt)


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
) -> WorkflowRun:
    copywriter = registered_agents()[COPYWRITER_ID]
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
            completion = await write_draft(calls["copywriter"], context.input)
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
            usage=usage.get(result.task_id),
        )
        for result in results
    ]
    return WorkflowRun(
        run_id=run_id,
        provider=run_provider(list(calls.values())),
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
