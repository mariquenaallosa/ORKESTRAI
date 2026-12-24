import asyncio

import pytest

from app import workflow
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import (
    PlanError,
    TaskContext,
    TaskError,
    TaskSpec,
    WorkflowDefinition,
)
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router


def definition(*tasks: TaskSpec) -> WorkflowDefinition:
    return WorkflowDefinition(id="test", tasks=tasks)


@pytest.mark.parametrize(
    ("tasks", "message"),
    [
        (
            (TaskSpec(id="a", agent="echo"), TaskSpec(id="a", agent="echo")),
            "Duplicate task id: a",
        ),
        (
            (TaskSpec(id="a", agent="echo", depends_on=("missing",)),),
            "Task a depends on unknown task missing",
        ),
        (
            (TaskSpec(id="a", agent="ghost"),),
            "Task a uses unregistered agent ghost",
        ),
        (
            (
                TaskSpec(id="a", agent="echo", depends_on=("b",)),
                TaskSpec(id="b", agent="echo", depends_on=("a",)),
            ),
            "Workflow has a dependency cycle",
        ),
        (
            (TaskSpec(id="a", agent="echo", depends_on=("a",)),),
            "Workflow has a dependency cycle",
        ),
    ],
)
def test_planner_rejects_invalid_workflows(tasks, message):
    with pytest.raises(PlanError, match=f"^{message}$"):
        build_plan(definition(*tasks), agents={"echo"})


def test_planner_orders_tasks_after_their_dependencies():
    plan = build_plan(
        definition(
            TaskSpec(id="review", agent="echo", depends_on=("write",)),
            TaskSpec(id="write", agent="echo"),
            TaskSpec(id="notes", agent="echo"),
        ),
        agents={"echo"},
    )

    assert [task.id for task in plan.tasks] == ["write", "review", "notes"]


def test_copy_review_is_declared_as_data():
    plan = build_plan(workflow.COPY_REVIEW, agents={"copywriter", "reviewer"})

    assert [(task.id, task.agent, task.depends_on) for task in plan.tasks] == [
        ("copywriter", "copywriter", ()),
        ("reviewer", "reviewer", ("copywriter",)),
    ]


def run(plan, handlers, *, cancelled=lambda: False):
    events = []
    results = asyncio.run(
        execute_plan(
            plan,
            Router(handlers),
            input="brief",
            on_status=lambda task_id, status: events.append((task_id, status)),
            cancelled=cancelled,
        )
    )
    return results, events


def three_tasks():
    return build_plan(
        definition(
            TaskSpec(id="a", agent="first"),
            TaskSpec(id="b", agent="second", depends_on=("a",)),
            TaskSpec(id="c", agent="third"),
        ),
        agents={"first", "second", "third"},
    )


def test_executor_passes_input_and_dependency_outputs():
    seen = {}

    async def first(context: TaskContext) -> str:
        seen["a"] = (context.input, dict(context.outputs))
        return "A"

    async def second(context: TaskContext) -> str:
        seen["b"] = (context.input, dict(context.outputs))
        return "B"

    async def third(context: TaskContext) -> str:
        return "C"

    results, events = run(
        three_tasks(), {"first": first, "second": second, "third": third}
    )

    assert seen == {"a": ("brief", {}), "b": ("brief", {"a": "A"})}
    assert [(r.task_id, r.status, r.output) for r in results] == [
        ("a", "completed", "A"),
        ("b", "completed", "B"),
        ("c", "completed", "C"),
    ]
    assert events == [
        ("a", "started"),
        ("a", "completed"),
        ("b", "started"),
        ("b", "completed"),
        ("c", "started"),
        ("c", "completed"),
    ]


def test_failed_task_skips_dependents_but_independent_tasks_run():
    async def first(_context):
        raise TaskError

    async def second(_context):
        raise AssertionError("a dependent of a failed task must not run")

    async def third(_context):
        return "C"

    results, events = run(
        three_tasks(), {"first": first, "second": second, "third": third}
    )

    assert [(r.task_id, r.status, r.output) for r in results] == [
        ("a", "failed", None),
        ("b", "skipped", None),
        ("c", "completed", "C"),
    ]
    assert events == [
        ("a", "started"),
        ("a", "failed"),
        ("b", "skipped"),
        ("c", "started"),
        ("c", "completed"),
    ]


def test_cancellation_marks_running_task_cancelled_and_skips_the_rest():
    cancellation = asyncio.Event()

    async def first(_context):
        cancellation.set()
        return "A"

    async def unexpected(_context):
        raise AssertionError("no task may start after cancellation")

    results, events = run(
        three_tasks(),
        {"first": first, "second": unexpected, "third": unexpected},
        cancelled=cancellation.is_set,
    )

    assert [(r.task_id, r.status, r.output) for r in results] == [
        ("a", "cancelled", None),
        ("b", "skipped", None),
        ("c", "skipped", None),
    ]
    assert events == [
        ("a", "started"),
        ("a", "cancelled"),
        ("b", "skipped"),
        ("c", "skipped"),
    ]


def test_unexpected_errors_are_not_swallowed():
    async def broken(_context):
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError, match="bug"):
        run(three_tasks(), {"first": broken, "second": broken, "third": broken})
