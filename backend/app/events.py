import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Engine

from app import storage
from app.workflow import WorkflowStepEvent


class EventBus:
    """Persist workflow events and wake the streams waiting for them.

    The bus lives in one server process. SQLite is the source of truth, so a
    subscriber that reconnects replays from the database instead of the bus.
    """

    def __init__(self) -> None:
        self._waiters: dict[UUID, set[asyncio.Event]] = {}

    def publish(self, engine: Engine, event: WorkflowStepEvent) -> int:
        sequence = storage.record_event(engine, event)
        self.notify(event.run_id)
        return sequence

    def notify(self, run_id: UUID) -> None:
        """Wake every subscriber of a run, such as after its status changes."""
        for waiter in self._waiters.get(run_id, ()):
            waiter.set()

    @contextmanager
    def subscribe(self, run_id: UUID) -> Iterator[asyncio.Event]:
        """Yield an event that is set on the run's next notification.

        Subscribe before reading the database so a change made between the read
        and the wait is not missed.
        """
        waiter = asyncio.Event()
        self._waiters.setdefault(run_id, set()).add(waiter)
        try:
            yield waiter
        finally:
            waiters = self._waiters[run_id]
            waiters.discard(waiter)
            if not waiters:
                del self._waiters[run_id]
