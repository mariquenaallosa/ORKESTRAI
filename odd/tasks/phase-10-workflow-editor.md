# Phase 10 — Visual workflow editor

Objective: build agent graphs in React Flow, validate, version and run them on the real engine with live node states.
Branch: feat/workflow-editor. Delivery: ask-on-risk. Runners: `uv run --locked pytest|ruff`, frontend `npm run lint|typecheck|test|build`, remotion-studio typecheck/test.

## Specs

Master plan "FASE 10 — Editor visual" (verbatim): "Integrar React Flow.", "Crear nodos.", "Conectar agentes.", "Configurar dependencias.", "Validar grafos.", "Ejecutar workflows.", "Mostrar estados en vivo." Resultado esperado: "Editor visual conectado al motor real." §17: "No crear únicamente una interfaz gráfica sin conexión con el motor." §16: "Una ejecución deberá conservar la versión del workflow con la que comenzó."

- S1 Definitions in `backend/config/workflows/<id>.yaml`: id, name, description, nodes (agent nodes only, with canvas position), edges, version; history `history/<id>/v<N>.yaml` like agents.
- S2 Validation `POST /workflows/validate` returns the full error list: unknown or disabled agent, cycle, repeated id, edge to a missing node, empty graph or more than 50 nodes. Reuse `build_plan`/`topological_order`. Invalid workflows are neither saved nor run.
- S3 Generic execution `POST /workflows/{id}/runs/background` with a brief, on the same engine, EventBus, SSE and cancellation as copy-review. Each agent node uses its profile's provider, model, instructions and skills, and receives the brief plus its dependencies' outputs. Simulated output is fixed text marked "not AI-generated".
- S4 Built-in copy-review and create-reel shown in the editor as read-only graphs, run through their existing endpoints.
- S5 Migration `0005` adds nullable `workflow_version` so each run keeps the version it started with. Native downgrade (no batch), round-trip test without losing events.
- S6 Frontend "Workflows" page with React Flow (`@xyflow/react`): add agents from a palette, connect, delete nodes and edges, validate (show errors), save, duplicate, run with a brief, nodes colored live from the run's SSE (pending, running, completed, failed, skipped, cancelled).
- S7 Event contract: step name becomes any validated id instead of `copywriter|reviewer|render|verify`; old events stay valid.
- S8 Acceptance: build a 3-agent graph, validate, save (v1), edit to v2 with v1 in history; a cycle or unknown agent is reported and neither saved nor run; running updates nodes live and stores `workflow_version` (simulated provider and fake Ollama, never the real one); copy-review and create-reel display as graphs and behave the same; all checks pass; migration round-trip keeps events. Independent verifier at the end (migration item 1, event contract item 3).

Out of scope: condition, approval, parallel, wait, subworkflow and tool nodes; parallel execution; templates; import/export; loops; tools or clients in generic workflows.

## Tasks

- [x] T1 S1,S2 — definitions store, validation, history, API (inline) — 609ab04
- [x] T2 S3,S5,S7 — generic execution, migration 0005, step id contract (inline) — ff41f11 (RED observed: 11 failing first)
- [x] T3 S4 — built-in workflows as read-only graphs (inline) — folded into 609ab04
- [x] T4 S6 — Workflows page with React Flow (inline) — a4ad292
- [x] T5 S8 — docs, full checks, independent verifier — da44b98 + verifier fixes in the next commit

Route evidence: dependent units (frontend depends on API, execution on definitions); no writer trigger; parent writes inline.

## Log

- L1 (2026-12-28) User approved the Phase 10 proposal, including `@xyflow/react`: "si".
- L2 T1–T4 done. Backend 210 passed, ruff clean. Frontend lint/typecheck/33 tests/build. @xyflow/react 13.1.0 installed with npm (lock synced); v13 uses NodeChangeset/EdgeChangeset with `changes.applyTo(...)` instead of applyNodeChanges. The Workflows page is lazy-loaded so the main bundle stays under 500 kB. Decisions: definitions API under /workflow-definitions (validate and runs under /workflows as specified); built-in ids reserved; node id "workflow" reserved for run-level events; graph runs return `workflow_version`; generic nodes use no tools.
- L3 Independent verifier (sonnet): S1, S2, S4–S7 PASS; S3/S8 PARTIAL with one blocker: a background run could be cancelled through another workflow's URL (`cancel_run` only checked the reel flag). Fixed by recording each pending run's workflow (`_run_workflows`) and cancelling only through it; regression test added (RED observed: 202 for copy-review/other). Advisories fixed: reserved ids on create/duplicate now give 422 with the reason (RED observed); editor edits use functional updates so a multi-element keyboard deletion removes every element (no jsdom test possible; React Flow deletion does not run there). Left as advisories: NaN position returns 500 (framework JSON encoding of the error); cancellation is cooperative between nodes; an agent removed between start validation and execution would leave the run `running`; downgrade drops workflow_version. Recheck: backend 214 passed, ruff clean, frontend 33 tests/lint/typecheck/build, verifier probes pass except 2 written as initial expectations (built-in routes answer for built-in ids, by design).
