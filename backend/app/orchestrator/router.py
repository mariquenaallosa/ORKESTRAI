from collections.abc import Awaitable, Callable, Mapping

from app.orchestrator.plan import PlanError, TaskContext, TaskSpec

Handler = Callable[[TaskContext], Awaitable[str]]


class Router:
    """Resolve each task's agent to the handler that runs it."""

    def __init__(self, handlers: Mapping[str, Handler]) -> None:
        self._handlers = dict(handlers)

    @property
    def agents(self) -> frozenset[str]:
        return frozenset(self._handlers)

    def route(self, task: TaskSpec) -> Handler:
        try:
            return self._handlers[task.agent]
        except KeyError:
            raise PlanError(
                f"Task {task.id} uses unregistered agent {task.agent}"
            ) from None
