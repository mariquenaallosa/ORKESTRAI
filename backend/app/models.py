from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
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
        "'result_unavailable')",
        name="ck_workflow_runs_status",
    ),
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
