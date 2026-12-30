"""Queries for workflow runs and their events in SQLite."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, Row, func, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models import (
    FINISHED_RUN_STATUSES,
    run_checkpoints,
    workflow_events,
    workflow_runs,
)
from app.workflow import WorkflowRun, WorkflowStep, WorkflowStepEvent

# Runs that record no further events until someone resumes them.
LISTED_RUN_STATUSES = (*FINISHED_RUN_STATUSES, "interrupted")
TERMINAL_RUN_STATUSES = (*LISTED_RUN_STATUSES, "result_unavailable")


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


def save_checkpoint(engine: Engine, run_id: UUID, step: WorkflowStep) -> None:
    """Save a step's final result as soon as it finishes."""
    values = {
        "run_id": str(run_id),
        "task_id": step.agent,
        "step": step.model_dump(mode="json"),
        "saved_at": datetime.now(UTC),
    }
    statement = sqlite_insert(run_checkpoints).values(**values)
    with engine.begin() as connection:
        connection.execute(
            statement.on_conflict_do_update(
                index_elements=["run_id", "task_id"],
                set_={"step": values["step"], "saved_at": values["saved_at"]},
            )
        )


def checkpoints(engine: Engine, run_id: UUID) -> dict[str, WorkflowStep]:
    """A run's checkpointed steps, in the order they finished."""
    with engine.connect() as connection:
        rows = connection.execute(
            select(run_checkpoints.c.task_id, run_checkpoints.c.step)
            .where(run_checkpoints.c.run_id == str(run_id))
            .order_by(run_checkpoints.c.saved_at)
        )
        return {row.task_id: WorkflowStep.model_validate(row.step) for row in rows}


def resumable_checkpoints(engine: Engine, run_id: UUID) -> dict[str, WorkflowStep]:
    """The checkpoints a resume reuses: completed steps only.

    A cancelled, skipped or failed step of an interrupted run runs again, so a
    crash right after a cancel does not leave the resumed run without them.
    """
    return {
        task_id: step
        for task_id, step in checkpoints(engine, run_id).items()
        if step.status == "completed"
    }


def interrupt_running_runs(engine: Engine) -> list[UUID]:
    """Mark every running run as interrupted; called before the server serves.

    Background runs live in the server process, so at startup any run still
    marked running was stopped by a crash or restart. This assumes one server
    process per database.
    """
    with engine.begin() as connection:
        run_ids = list(
            connection.execute(
                select(workflow_runs.c.run_id).where(
                    workflow_runs.c.status == "running"
                )
            ).scalars()
        )
        connection.execute(
            update(workflow_runs)
            .where(
                workflow_runs.c.run_id.in_(run_ids),
                workflow_runs.c.status == "running",
            )
            .values(status="interrupted", finished_at=datetime.now(UTC))
        )
    return [UUID(run_id) for run_id in run_ids]


def claim_resume(engine: Engine, run_id: UUID) -> bool:
    """Move an interrupted run back to running; only one caller can win."""
    with engine.begin() as connection:
        result = connection.execute(
            update(workflow_runs)
            .where(
                workflow_runs.c.run_id == str(run_id),
                workflow_runs.c.status == "interrupted",
            )
            .values(status="running", finished_at=None)
        )
    return result.rowcount == 1


def list_finished_runs(
    engine: Engine, workflow_id: str, client_id: str | None = None
) -> list[Row]:
    """List a workflow's finished runs, only the client's when one is given."""
    query = select(
        workflow_runs.c.run_id,
        workflow_runs.c.status,
        # An interrupted run learns its provider only when it finishes.
        func.coalesce(workflow_runs.c.provider, "unknown").label("provider"),
        workflow_runs.c.brief,
    ).where(
        workflow_runs.c.status.in_(LISTED_RUN_STATUSES),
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
