"""Workflow runs and events

Revision ID: 0001
Revises:
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("workflow_id", sa.String, nullable=False),
        sa.Column("brief", sa.Text, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("provider", sa.String),
        sa.Column("steps", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled', "
            "'result_unavailable')",
            name="ck_workflow_runs_status",
        ),
    )
    op.create_table(
        "workflow_events",
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sequence", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("step", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("timestamp", sa.String, nullable=False),
        sa.Column("reason", sa.String),
    )


def downgrade() -> None:
    op.drop_table("workflow_events")
    op.drop_table("workflow_runs")
