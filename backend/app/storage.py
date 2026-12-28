"""Queries for workflow runs and their events in SQLite."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, Row, func, insert, select, update

from app.models import FINISHED_RUN_STATUSES, workflow_events, workflow_runs
from app.workflow import WorkflowRun, WorkflowStepEvent

TERMINAL_RUN_STATUSES = (*FINISHED_RUN_STATUSES, "result_unavailable")


def create_run(
    engine: Engine,
    *,
    run_id: UUID,
    workflow_id: str,
    brief: str,
    client_id: str | None = None,
    workflow_version: int | None = None,
) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(workflow_runs).values(
                run_id=str(run_id),
                workflow_id=workflow_id,
                client_id=client_id,
                workflow_version=workflow_version,
                brief=brief,
                status="running",
                created_at=datetime.now(UTC),
            )
        )


def save_result(engine: Engine, run: WorkflowRun) -> None:
    with engine.begin() as connection:
        connection.execute(
            update(workflow_runs)
            .where(workflow_runs.c.run_id == str(run.run_id))
            .values(
                status=run.status,
                provider=run.provider,
                steps=[step.model_dump(mode="json") for step in run.steps],
                finished_at=datetime.now(UTC),
            )
        )


def mark_result_unavailable(engine: Engine, run_id: UUID) -> None:
    with engine.begin() as connection:
        connection.execute(
            update(workflow_runs)
            .where(workflow_runs.c.run_id == str(run_id))
            .values(status="result_unavailable", finished_at=datetime.now(UTC))
        )


def get_run(engine: Engine, run_id: UUID) -> Row | None:
    with engine.connect() as connection:
        return connection.execute(
            select(workflow_runs).where(workflow_runs.c.run_id == str(run_id))
        ).first()


def list_finished_runs(
    engine: Engine, workflow_id: str, client_id: str | None = None
) -> list[Row]:
    """List a workflow's finished runs, only the client's when one is given."""
    query = select(
        workflow_runs.c.run_id,
        workflow_runs.c.status,
        workflow_runs.c.provider,
        workflow_runs.c.brief,
    ).where(
        workflow_runs.c.status.in_(FINISHED_RUN_STATUSES),
        workflow_runs.c.workflow_id == workflow_id,
    )
    if client_id is not None:
        query = query.where(workflow_runs.c.client_id == client_id)
    with engine.connect() as connection:
        return list(connection.execute(query.order_by(workflow_runs.c.run_id)))


def run_is_finished(engine: Engine, run_id: UUID) -> bool:
    """Whether a run will record no further events."""
    run = get_run(engine, run_id)
    return run is not None and run.status in TERMINAL_RUN_STATUSES


def record_event(engine: Engine, event: WorkflowStepEvent) -> int:
    """Append an event to its run and return its sequence number."""
    run_id = str(event.run_id)
    with engine.begin() as connection:
        sequence = connection.execute(
            select(func.coalesce(func.max(workflow_events.c.sequence), 0) + 1).where(
                workflow_events.c.run_id == run_id
            )
        ).scalar_one()
        connection.execute(
            insert(workflow_events).values(
                run_id=run_id,
                sequence=sequence,
                step=event.step,
                status=event.status,
                timestamp=event.timestamp.isoformat(),
                reason=event.reason,
                skills=event.skills,
                tool=event.tool,
                progress=event.progress,
            )
        )
    return sequence


def events_after(
    engine: Engine, run_id: UUID, sequence: int = 0
) -> list[tuple[int, WorkflowStepEvent]]:
    """Return a run's events after a sequence number, in order."""
    with engine.connect() as connection:
        rows = connection.execute(
            select(workflow_events)
            .where(
                workflow_events.c.run_id == str(run_id),
                workflow_events.c.sequence > sequence,
            )
            .order_by(workflow_events.c.sequence)
        )
        return [
            (
                row.sequence,
                WorkflowStepEvent(
                    run_id=row.run_id,
                    step=row.step,
                    status=row.status,
                    timestamp=row.timestamp,
                    reason=row.reason,
                    skills=row.skills,
                    tool=row.tool,
                    progress=row.progress,
                ),
            )
            for row in rows
        ]
