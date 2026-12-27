# Development status

## Phase 1: Local API

FastAPI, Uvicorn, and a tested `GET /health` endpoint are available. The health
endpoint reports API liveness only.

## Phase 2: Simulated copywriter

The API accepts a non-blank brief, calls a simulated provider, and returns a
fixed draft explicitly labeled as simulated. Successful runs keep the brief,
result, and completion event in a local JSON artifact. See the
[README](../README.md#try-the-simulated-copywriter) to try it.

The static agent registry lists the copywriter through `GET /agents` and
provides the handler used to execute it. Agents cannot be added at runtime.

The simulator is still the default. The opt-in Ollama adapter uses the locally
installed `llama3.2:3b` model over loopback and records successful drafts in
the same artifact format. Cloud providers are not implemented.

## Phase 3: First sequential workflow

The copy-and-review workflow reuses the registered copywriter, passes a
successful draft to the reviewer, and records the final state of both steps.
It supports the simulator and local Ollama.

Workflows are declared as data and run by a basic orchestrator in
`backend/app/orchestrator/` (Planner, Router, Scheduler, Executor, Supervisor).
The planner rejects duplicate task IDs, unknown dependencies, unregistered
agents, and cycles. Tasks run one at a time after their dependencies; a failed
task skips its dependents while independent tasks still run. See
[ADR 0001](adr/0001-own-orchestration-engine.md). There is no workflow editor,
parallel execution, or retry policy yet.

Saved runs can be retrieved by ID and listed, and each run records per-step
events that are exposed as a JSON snapshot. Runs can also start in the
background and return a run ID immediately.

Background runs stream their events live over resumable SSE, with `Last-Event-ID`
support. They can be cancelled cooperatively; a cancelled run ends with a
`workflow` / `cancelled` event. Background runs and cancellation live in a
single server process: they are not queued durably and do not survive restarts.
See the [README](../README.md#stream-workflow-events) for usage.

## Phase 4: Persistence and events

Workflow runs and their events are stored in SQLite
(`backend/data/orkestrai.db`) through SQLAlchemy, with the schema managed by
Alembic migrations applied on first use. Each run has a status (`running`,
`completed`, `failed`, `cancelled`, or `result_unavailable`), and saved runs
and events survive a server restart. An in-process event bus persists each
event and wakes the SSE streams waiting for it, so streams no longer poll. See
[ADR 0002](adr/0002-sqlite-persistence-and-event-bus.md).

Standalone copywriter runs are still saved as JSON files in
`backend/data/runs/`. Workflow runs saved as JSON before this phase are not
imported. Runs interrupted by a restart stay `running`, and the API reports
them as not found; they are not resumed.
