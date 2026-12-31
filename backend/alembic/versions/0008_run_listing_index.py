"""Index runs by workflow, in run order, for run listings

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-31
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_workflow_runs_workflow_id_run_id",
        "workflow_runs",
        ["workflow_id", "run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_runs_workflow_id_run_id", table_name="workflow_runs")
