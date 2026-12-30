"""Interrupted runs and per-step checkpoints

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD_STATUSES = "'running', 'completed', 'failed', 'cancelled', 'result_unavailable'"
NEW_STATUSES = f"{OLD_STATUSES}, 'interrupted'"
EVENTS_BACKUP = "_workflow_events_0007"


def runs_table(statuses: str) -> sa.Table:
    """workflow_runs as of 0006, with the given status check."""
    return sa.Table(
        "workflow_runs",
        sa.MetaData(),
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("workflow_id", sa.String, nullable=False),
        sa.Column("brief", sa.Text, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("provider", sa.String),
        sa.Column("steps", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("client_id", sa.String),
        sa.Column("workflow_version", sa.Integer),
        sa.CheckConstraint(f"status IN ({statuses})", name="ck_workflow_runs_status"),
    )


def rebuild_runs(statuses: str) -> None:
    """Recreate workflow_runs with a new status check, keeping every event.

    SQLite cannot change a CHECK in place, so batch mode copies the table and
    drops the old one. With foreign keys on, that drop deletes every event
    through ON DELETE CASCADE, so the events are copied aside and restored in
    the same transaction.
    """
    # SQLite may keep a CREATE TABLE from a failed earlier attempt, which
    # would block every retry.
    op.execute(f"DROP TABLE IF EXISTS {EVENTS_BACKUP}")
    op.execute(
        f"CREATE TABLE {EVENTS_BACKUP} ("
        "run_id VARCHAR(36) NOT NULL, sequence INTEGER NOT NULL, "
        "step VARCHAR NOT NULL, status VARCHAR NOT NULL, "
        "timestamp VARCHAR NOT NULL, reason VARCHAR, skills JSON, "
        "tool VARCHAR, progress FLOAT)"
    )
    columns = (
        "run_id, sequence, step, status, timestamp, reason, skills, tool, progress"
    )
    op.execute(
        f"INSERT INTO {EVENTS_BACKUP} ({columns}) SELECT {columns} FROM workflow_events"
    )
    with op.batch_alter_table(
        "workflow_runs", copy_from=runs_table(statuses), recreate="always"
    ):
        pass
    op.execute("DELETE FROM workflow_events")
    op.execute(
        f"INSERT INTO workflow_events ({columns}) SELECT {columns} FROM {EVENTS_BACKUP}"
    )
    op.execute(f"DROP TABLE {EVENTS_BACKUP}")


def upgrade() -> None:
    rebuild_runs(NEW_STATUSES)
    op.create_table(
        "run_checkpoints",
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("task_id", sa.String, primary_key=True),
        sa.Column("step", sa.JSON, nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("run_checkpoints")
    # Older versions cannot resume a run, so an interrupted run counts as failed.
    op.execute(
        "UPDATE workflow_runs SET status = 'failed' WHERE status = 'interrupted'"
    )
    rebuild_runs(OLD_STATUSES)
