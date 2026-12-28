"""Record the client a workflow run belongs to

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A nullable column is added in place; runs saved before clients existed
    # keep a NULL client.
    op.add_column("workflow_runs", sa.Column("client_id", sa.String))


def downgrade() -> None:
    # Drop the column in place (SQLite 3.35+). Batch mode would copy and drop
    # the table, and with foreign keys on that deletes every run's events.
    op.execute("ALTER TABLE workflow_runs DROP COLUMN client_id")
