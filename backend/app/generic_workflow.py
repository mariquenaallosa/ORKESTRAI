"""Run a saved workflow graph: each node runs its agent's profile."""

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from uuid import UUID

from app.agents import registered_agents
from app.catalog import Catalog, get_catalog
from app.copywriter import COPYWRITER_ID, SIMULATED_PROVIDER
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import TaskContext, TaskError, TaskResult
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router
from app.profiles import profile_skills
from app.providers import ProviderError, TokenUsage
from app.workflow import (
    RETRY_OR_FAILURE,
    Retry,
    WorkflowRun,
    WorkflowStep,
    WorkflowStepEvent,
    agent_call,
    call_model,
    finished_results,
    run_provider,
    workflow_status,
)
from app.workflow_defs import WorkflowGraph, to_definition


class GraphRun(WorkflowRun):
    workflow_version: int | None = None


def node_prompt(brief: str, outputs: dict[str, str]) -> str:
    """The brief followed by each dependency's output, in dependency order."""
    sections = [f"Brief:\n{brief}"]
    sections.extend(f"Output of {node}:\n{text}" for node, text in outputs.items())
    return "\n\n".join(sections)


async def run_graph(
    graph: WorkflowGraph,
    brief: str,
    *,
    run_id: UUID,
    record_event: Callable[[WorkflowStepEvent], None],
    cancellation: asyncio.Event | None = None,
    catalog: Catalog | None = None,
    previous: Mapping[str, WorkflowStep] | None = None,
    save_step: Callable[[WorkflowStep], None] | None = None,
) -> GraphRun:
    """Run a validated graph; callers check it with ``validation_errors`` first.

    ``previous`` holds the checkpoints of a resumed run.
    """
    catalog = catalog or get_catalog()
    previous = previous or {}
    definition = to_definition(graph)
    agents = {task.agent for task in definition.tasks}
    global_provider = registered_agents()[COPYWRITER_ID].provider
    calls = {
        task.id: agent_call(
            catalog.profiles[task.agent],
            profile_skills(catalog.profiles[task.agent], catalog.skills),
            global_provider,
        )
        for task in definition.tasks
    }
    node_agents = {task.id: task.agent for task in definition.tasks}
    usage: dict[str, TokenUsage | None] = {}

    def emit(task_id: str, status: str) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=task_id,
                status=status,
                timestamp=datetime.now(UTC),
                reason="provider_error" if status in RETRY_OR_FAILURE else None,
                skills=[skill.id for skill in calls[task_id].skills]
                if status == "started"
                else None,
            )
        )

    async def run_node(context: TaskContext) -> str:
        profile = catalog.profiles[node_agents[context.task_id]]
        call = calls[context.task_id]
        if call.provider == SIMULATED_PROVIDER:
            return f"Sample output from {profile.name} (not AI-generated)."
        system = f"You are {profile.name}. {profile.role}"
        try:
            completion = await call_model(
                call,
                system,
                node_prompt(context.input, dict(context.outputs)),
                Retry(
                    on_retry=lambda: emit(context.task_id, "retrying"),
                    cancelled=cancelled,
                ),
            )
        except ProviderError as exc:
            raise TaskError from exc
        usage[context.task_id] = completion.usage
        return completion.text

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    def step_of(result: TaskResult) -> WorkflowStep:
        if result.task_id in previous:
            return previous[result.task_id]
        return WorkflowStep(
            agent=result.task_id,
            status=result.status,
            output=result.output,
            skills=[]
            if result.status == "skipped"
            else [skill.id for skill in calls[result.task_id].skills],
            usage=usage.get(result.task_id),
        )

    router = Router({agent: run_node for agent in agents})
    results = await execute_plan(
        build_plan(definition, router.agents),
        router,
        input=brief,
        on_status=emit,
        cancelled=cancelled,
        finished=finished_results(previous),
        on_result=None if save_step is None else lambda r: save_step(step_of(r)),
    )
    steps = [step_of(result) for result in results]
    return GraphRun(
        run_id=run_id,
        provider=run_provider(list(calls.values())),
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
        workflow_version=graph.version,
    )
