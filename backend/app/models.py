from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)

FINISHED_RUN_STATUSES = ("completed", "failed", "cancelled")

metadata = MetaData()

workflow_runs = Table(
    "workflow_runs",
    metadata,
    Column("run_id", String(36), primary_key=True),
    Column("workflow_id", String, nullable=False),
    # The client a run produces for; NULL for runs that belong to no client.
    Column("client_id", String),
    # The saved workflow version a run started with; NULL for built-ins.
    Column("workflow_version", Integer),
    Column("brief", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("provider", String),
    Column("steps", JSON),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
    CheckConstraint(
        "status IN ('running', 'completed', 'failed', 'cancelled', "
        "'result_unavailable', 'interrupted')",
        name="ck_workflow_runs_status",
    ),
    # Run listings filter by workflow and return runs in run_id order; with
    # 10,000 runs this index halves their time (scripts/benchmark.py).
    Index("ix_workflow_runs_workflow_id_run_id", "workflow_id", "run_id"),
)

workflow_events = Table(
    "workflow_events",
    metadata,
    Column(
        "run_id",
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # Per-run position, starting at 1. It is also the SSE event ID.
    Column("sequence", Integer, primary_key=True, autoincrement=False),
    Column("step", String, nullable=False),
    Column("status", String, nullable=False),
    # ISO 8601 text keeps the original timezone, which SQLite would drop.
    Column("timestamp", String, nullable=False),
    Column("reason", String),
    # Skills loaded when a step starts, and the tool a tool event refers to.
    Column("skills", JSON),
    Column("tool", String),
    # Render progress from 0 to 1, on progress events only.
    Column("progress", Float),
)

# A finished step of a run, saved as soon as it finishes so an interrupted run
# can resume without repeating it.
run_checkpoints = Table(
    "run_checkpoints",
    metadata,
    Column(
        "run_id",
        String(36),
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("task_id", String, primary_key=True),
    # The WorkflowStep as JSON: status, output, skills, tools and usage.
    Column("step", JSON, nullable=False),
    Column("saved_at", DateTime(timezone=True), nullable=False),
)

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

social_posts = Table(
    "social_posts",
    metadata,
    Column("post_id", String(36), primary_key=True),
    Column("client_id", String, nullable=False, index=True),
    Column("network", String, nullable=False),
    Column("account", String, nullable=False),
    Column("text", Text, nullable=False),
    # An optional file of a finished create-reel run of the same client.
    Column("run_id", String(36)),
    Column("media_file", String),
    # ISO 8601 in UTC with seconds, so text order is time order.
    Column("scheduled_at", String, nullable=False, index=True),
    Column("publisher", String, nullable=False),
    Column("status", String, nullable=False),
    # Raised by every change, for optimistic edits and single claims.
    Column("version", Integer, nullable=False),
    Column("approved_by", String),
    # The publisher's result, such as the simulated "not published" record.
    Column("result", JSON),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    Column("published_at", String),
    CheckConstraint(
        "status IN (" + ", ".join(f"'{status}'" for status in POST_STATUSES) + ")",
        name="ck_social_posts_status",
    ),
)

social_post_events = Table(
    "social_post_events",
    metadata,
    Column(
        "post_id",
        String(36),
        ForeignKey("social_posts.post_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # Per-post position, starting at 1. It is also the SSE event ID.
    Column("sequence", Integer, primary_key=True, autoincrement=False),
    Column("action", String, nullable=False),
    Column("from_status", String),
    Column("to_status", String, nullable=False),
    # "user" for the API, "scheduler" or "publisher" for automatic changes.
    Column("actor", String, nullable=False),
    Column("reason", Text),
    Column("timestamp", String, nullable=False),
)
