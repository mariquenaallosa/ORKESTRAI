from collections.abc import Callable, Mapping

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
ResultListener = Callable[[TaskResult], None]


async def execute_plan(
    plan: Plan,
    router: Router,
    *,
    input: str,
    on_status: StatusListener,
    cancelled: Callable[[], bool],
    finished: Mapping[str, TaskResult] | None = None,
    on_result: ResultListener | None = None,
) -> list[TaskResult]:
    """Run plan tasks one at a time, in order, reporting each status change.

    A task is skipped when the run was cancelled before it started or when a
    dependency did not complete. Only TaskError counts as a task failure; any
    other exception is a bug and propagates.

    Tasks in ``finished``, the checkpoints of an interrupted run, keep their
    saved result and are not run again. ``on_result`` receives each task's
    result as soon as it is final, so it can be checkpointed.
    """
    results: dict[str, TaskResult] = {}
    finished = finished or {}

    def finish(task: TaskSpec, status: TaskStatus, output: str | None = None) -> None:
        result = TaskResult(task_id=task.id, status=status, output=output)
        results[task.id] = result
        on_status(task.id, status)
        if on_result is not None:
            on_result(result)

    for task in plan.tasks:
        if task.id in finished:
            results[task.id] = finished[task.id]
            continue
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
