"""Record render progress on workflow events

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A nullable column is added in place, so existing events are kept as is.
    op.add_column("workflow_events", sa.Column("progress", sa.Float))


def downgrade() -> None:
    # SQLite cannot drop columns in place; batch mode copies the table.
    with op.batch_alter_table("workflow_events") as batch:
        batch.drop_column("progress")
