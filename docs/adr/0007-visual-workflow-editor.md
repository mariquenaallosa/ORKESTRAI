# ADR 0007: Visual workflow editor on the real engine

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 10 of the master plan asks for a React Flow editor that creates nodes,
connects agents, configures dependencies, validates graphs, runs workflows,
and shows live states. Section 17 says the editor must represent real
workflows and must not be only an interface without the engine. Section 16
asks for directed acyclic graphs at first, versioning, and that a run keeps
the workflow version it started with.

## Decision

- Store graphs as YAML in `backend/config/workflows/`, with the same history,
  version check, atomic writes, and symbolic link refusal as agent profiles.
- Only agent nodes exist for now. An edge `a -> b` becomes a dependency of
  `b` on `a`, so a graph converts directly into the engine's tasks. Validation
  reuses the engine's planner order and cycle check and returns every error.
- Saved graphs run through the existing executor, event bus, SSE stream, and
  cancellation. One generic handler runs each node with its agent's provider,
  model, instructions, and skills; the built-in workflows keep their own code.
- The graph is read and validated when a run starts, and the run keeps that
  version in the new `workflow_version` column (migration `0005`). The column
  is dropped in place on downgrade, like `0004`, so events are not deleted.
- Event step names become validated ids instead of a fixed list. Old events
  keep their names, and `workflow` stays reserved for run-level events.
- Built-in workflows are shown as read-only graphs built from their code
  definitions, and their ids are reserved.
- The editor uses `@xyflow/react`, as the master plan names. The graph is
  owned by the editor; React Flow keeps only measurement, drag, and selection
  state. The page loads on demand to keep the main bundle small.

## Consequences

- What the editor draws is what the engine runs, and each run can be traced to
  the exact graph version in `history/`.
- Nodes run one at a time, so a large graph with Ollama is slow.
- Saved graphs do not use tools or client context yet, so reels still need the
  built-in workflow.
- Clients that typed step names as a fixed list must accept any id.
