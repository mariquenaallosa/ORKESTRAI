# ADR 0002: SQLite persistence and event bus

- Status: Accepted
- Date: 2026-12-24

## Context

Workflow results lived in one JSON file per run, events in one JSONL file per
run, and storage failures in marker files. Event streams polled those files
every 100 ms. The master plan asks for SQLite with SQLAlchemy and Alembic,
persisted events, run states, and SSE with reconnection.

## Decision

- Store workflow runs and events in `backend/data/orkestrai.db`, defined in
  `backend/app/models.py` with SQLAlchemy Core and created by Alembic
  migrations in `backend/alembic/`.
- Apply migrations automatically on the first database use, so a local user
  runs no extra command.
- Use synchronous SQLAlchemy without `aiosqlite`. Local SQLite writes take
  microseconds, and this avoids one more dependency.
- Enable `foreign_keys` and WAL on every connection so streams can read while a
  background run writes.
- Give each event a per-run `sequence`, unique with its run ID. It is also the
  SSE event ID, so `Last-Event-ID` reconnection works as before.
- Track a run's status in the database. `result_unavailable` replaces the old
  storage-failure marker file.
- Add an in-process `EventBus` (`backend/app/events.py`). Publishing persists
  the event and wakes subscribed streams. Streams subscribe before reading the
  database, so a change between the read and the wait is not missed.

## Consequences

- HTTP endpoints, status codes, response bodies, and event sequences are
  unchanged.
- Streams receive events without polling; the 30-second window remains.
- The bus only reaches streams in the same server process. SQLite stays the
  source of truth, so reconnecting clients replay from it.
- Workflow runs saved as JSON before this change are not imported. Standalone
  copywriter runs are still JSON files.
- Tests that inspected files now inspect the database through
  `backend/tests/conftest.py`, which gives each test its own database file.
