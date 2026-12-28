"""Record the workflow version a run started with

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Built-in workflows have no saved version, so their runs keep NULL.
    op.add_column("workflow_runs", sa.Column("workflow_version", sa.Integer))


def downgrade() -> None:
    # Drop the column in place (SQLite 3.35+). Batch mode would copy and drop
    # the table, and with foreign keys on that deletes every run's events.
    op.execute("ALTER TABLE workflow_runs DROP COLUMN workflow_version")
