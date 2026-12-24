from collections.abc import Mapping, Sequence

from app.orchestrator.plan import PlanError, TaskResult, TaskSpec


def topological_order(tasks: Sequence[TaskSpec]) -> tuple[TaskSpec, ...]:
    """Order tasks after their dependencies, keeping declaration order on ties."""
    ordered: list[TaskSpec] = []
    placed: set[str] = set()
    pending = list(tasks)
    while pending:
        ready = next(
            (task for task in pending if placed.issuperset(task.depends_on)), None
        )
        if ready is None:
            raise PlanError("Workflow has a dependency cycle")
        ordered.append(ready)
        placed.add(ready.id)
        pending.remove(ready)
    return tuple(ordered)


def is_ready(task: TaskSpec, results: Mapping[str, TaskResult]) -> bool:
    """A task may run only when every dependency completed."""
    return all(
        dependency in results and results[dependency].status == "completed"
        for dependency in task.depends_on
    )
