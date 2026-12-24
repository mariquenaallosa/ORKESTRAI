# ADR 0001: Own orchestration engine

- Status: Accepted
- Date: 2026-12-24

## Context

The first copy-and-review workflow hardcoded its step sequence, error handling,
and cancellation in one function. Each new workflow would have repeated that
logic. The master plan asks for a basic orchestrator (Planner, Router,
Scheduler, Executor, Supervisor) before adopting frameworks such as LangGraph or
CrewAI, so that the engine is understood first.

## Decision

Build a small engine in `backend/app/orchestrator/`:

- `plan.py`: workflows are data. A `WorkflowDefinition` lists `TaskSpec`s with
  an agent and the task IDs they depend on.
- `planner.py`: deterministic validation (duplicate IDs, unknown dependencies,
  unregistered agents, cycles) that produces a `Plan` ordered after its
  dependencies. No AI is involved.
- `router.py`: maps each task's agent to the async handler that runs it.
- `scheduler.py`: topological ordering and the readiness rule (every
  dependency completed).
- `executor.py`: runs tasks one at a time and reports each status change.
- `supervisor.py`: decides a started task's final status; cancellation wins
  over success and failure.

Handlers raise `TaskError` for expected failures such as provider errors. Any
other exception is treated as a bug and propagates.

The copy-and-review workflow is now a definition run by this engine. Its API,
stored JSON, and event sequence are unchanged.

## Consequences

- New workflows are declared, not hand-coded.
- A failed task skips its dependents; independent tasks still run.
- Execution is sequential. Parallel execution, retries, and SQLite persistence
  are out of scope for this decision.
- The reviewer is resolved by the workflow's router, not the public agent
  registry, so `GET /agents` still lists only the copywriter.
