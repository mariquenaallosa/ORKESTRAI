from collections.abc import Callable

from app.orchestrator.plan import (
    Plan,
    TaskContext,
    TaskError,
    TaskResult,
    TaskSpec,
    TaskStatus,
)
from app.orchestrator.router import Router
from app.orchestrator.scheduler import is_ready
from app.orchestrator.supervisor import assess

StatusListener = Callable[[str, TaskStatus | str], None]


async def execute_plan(
    plan: Plan,
    router: Router,
    *,
    input: str,
    on_status: StatusListener,
    cancelled: Callable[[], bool],
) -> list[TaskResult]:
    """Run plan tasks one at a time, in order, reporting each status change.

    A task is skipped when the run was cancelled before it started or when a
    dependency did not complete. Only TaskError counts as a task failure; any
    other exception is a bug and propagates.
    """
    results: dict[str, TaskResult] = {}

    def finish(task: TaskSpec, status: TaskStatus, output: str | None = None) -> None:
        results[task.id] = TaskResult(task_id=task.id, status=status, output=output)
        on_status(task.id, status)

    for task in plan.tasks:
        if cancelled() or not is_ready(task, results):
            finish(task, "skipped")
            continue

        handler = router.route(task)
        context = TaskContext(
            task_id=task.id,
            input=input,
            outputs={
                dependency: results[dependency].output or ""
                for dependency in task.depends_on
            },
        )
        on_status(task.id, "started")
        try:
            output = await handler(context)
        except TaskError:
            finish(task, assess(failed=True, cancelled=cancelled()))
            continue

        status = assess(failed=False, cancelled=cancelled())
        finish(task, status, output if status == "completed" else None)

    return list(results.values())
