"""Record skills and tools on workflow events

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite adds nullable columns in place, so existing events are kept as is.
    op.add_column("workflow_events", sa.Column("skills", sa.JSON))
    op.add_column("workflow_events", sa.Column("tool", sa.String))


def downgrade() -> None:
    # SQLite cannot drop columns in place; batch mode copies the table.
    with op.batch_alter_table("workflow_events") as batch:
        batch.drop_column("tool")
        batch.drop_column("skills")
