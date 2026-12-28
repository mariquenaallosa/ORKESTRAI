"""Add social posts and their history

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

POST_STATUSES = (
    "draft",
    "pending_approval",
    "approved",
    "scheduled",
    "published",
    "failed",
    "rejected",
    "cancelled",
)


def upgrade() -> None:
    op.create_table(
        "social_posts",
        sa.Column("post_id", sa.String(36), primary_key=True),
        sa.Column("client_id", sa.String, nullable=False),
        sa.Column("network", sa.String, nullable=False),
        sa.Column("account", sa.String, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("run_id", sa.String(36)),
        sa.Column("media_file", sa.String),
        sa.Column("scheduled_at", sa.String, nullable=False),
        sa.Column("publisher", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("approved_by", sa.String),
        sa.Column("result", sa.JSON),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("updated_at", sa.String, nullable=False),
        sa.Column("published_at", sa.String),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in POST_STATUSES) + ")",
            name="ck_social_posts_status",
        ),
    )
    op.create_index("ix_social_posts_client_id", "social_posts", ["client_id"])
    op.create_index("ix_social_posts_scheduled_at", "social_posts", ["scheduled_at"])
    op.create_table(
        "social_post_events",
        sa.Column(
            "post_id",
            sa.String(36),
            sa.ForeignKey("social_posts.post_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sequence", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("from_status", sa.String),
        sa.Column("to_status", sa.String, nullable=False),
        sa.Column("actor", sa.String, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("timestamp", sa.String, nullable=False),
    )


def downgrade() -> None:
    # Only the new tables go; workflow runs and their events are untouched.
    op.drop_table("social_post_events")
    op.drop_index("ix_social_posts_scheduled_at", table_name="social_posts")
    op.drop_index("ix_social_posts_client_id", table_name="social_posts")
    op.drop_table("social_posts")
