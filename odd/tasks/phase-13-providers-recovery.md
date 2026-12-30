# Phase 13: Providers, checkpoints and recovery

Objective: pluggable local model providers (simulated, Ollama, OpenAI-compatible on loopback), per-step checkpoints, recovery of interrupted runs, and retries.
Branch: feat/providers-recovery · Delivery: ask-on-risk · Runners: `uv run --locked pytest` (backend), `npm test` / lint / tsc / build (frontend).

## Specs

Approved scope (proposal accepted with "si", 2026-12-30). Acceptance criteria quoted verbatim from the approved proposal:

- S1 Provider adapters: a `Provider` protocol with a registry; providers `simulated`, `ollama` and `openai-compatible` (LM Studio, llama.cpp, vLLM). Base URL configurable by environment variable, "pero solo se aceptarían direcciones loopback". No API keys. Token usage saved when the provider reports it. An endpoint lists the models of each provider.
  - "Un paso con `openai-compatible` contra un servidor local falso devuelve texto y guarda los tokens."
  - "Una URL base no loopback devuelve 422 o falla al cargar."
- S2 Checkpoints: the result of each step is saved as soon as it finishes (migration `0007`).
- S3 Recovery: at startup, runs left `running` become `interrupted`; `POST /workflows/runs/{id}/resume` runs only the missing steps using the checkpointed results; applies to copy-review and saved workflows; `create-reel` is marked `interrupted` but is not resumed.
  - "Si se mata el proceso a mitad de una ejecución, al reiniciar queda `interrupted`."
  - "Un resume ejecuta solo los pasos que faltan, y el resultado final coincide con el de una ejecución sin cortes."
  - "Dos resumes simultáneos de la misma ejecución producen una sola reanudación."
- S4 Retries: `limits.max_retries` applies to provider errors only, before any tool runs; each retry records an event.
  - "Con `max_retries=2`, un proveedor que falla una vez y después responde completa el paso, con dos eventos de intento."
- S5 Frontend: a "Resume" button in the run detail and the `interrupted` status.
- S6 Docs: README, DEVELOPMENT_STATUS, ADR 0010 (providers and recovery, including the LangGraph evaluation).
  - "Todos los tests actuales siguen pasando."
- Out of scope (approved): LangGraph adoption, MCP, parallel and conditional nodes, cloud providers, token streaming.

## Tasks

- [x] T1 S1 provider registry, openai-compatible adapter, loopback guard, model listing, token usage · inline · 37e790d
- [x] T2 S4 retries on provider errors · inline · 3899b88
- [x] T3 S2/S3 migration 0007: `interrupted` run status and `run_checkpoints` table · inline · Risk item 1 (own commit) · 8082be8
- [x] T4 S2/S3 checkpoints, startup sweep, resume endpoints with a single-winner guard · inline · Risk item 4 · 9e21aed
- [x] T5 S5 frontend: interrupted status, Resume button, openai-compatible provider option · inline · db774dc
- [x] T6 S6 docs, ADR 0010, acceptance in temp dirs · inline · 5ba4595

## Log

- L1 (2026-12-30) User: "arma fase 13", then "si" to the proposal (recorte: adaptadores de proveedor, checkpoints, recuperación, reintentos; fuera: LangGraph, MCP, nodos paralelos/condicionales, proveedores cloud, streaming).
- L2 (2026-12-30) Map: providers are string literals with `if provider != "ollama"` dispatch in workflow.py, generic_workflow.py; ollama.py hard-codes 127.0.0.1:11434; no token usage; executor sequential; step results saved only at the end; interrupted runs stay `running`; `max_retries` stored but unused. Migration risk: rebuilding `workflow_runs` to change its CHECK drops the table, and `workflow_events` cascades on delete with foreign keys ON, so the migration must preserve events explicitly.
- L3 (2026-12-30) Design note: the simulated provider keeps its existing canned outputs per call site; the registry holds the model providers. Token usage is stored on the step (steps JSON and checkpoints) rather than on events, which have no column for it.
- L4 (2026-12-30) T1: providers.py registry (ollama, openai-compatible), loopback guard at startup, on the models endpoint and on calls; GET /providers and /providers/{id}/models; usage on steps, omitted when the provider reports none so existing step shapes are unchanged. Two tests moved from the old seams (call_ollama, workflow.generate_draft) to call_model and OllamaProvider.complete. Suite 296 passed.
- L5 (2026-12-30) T2: call_model retries ProviderError up to max_retries, emitting a "retrying" event (reason provider_error) before each new attempt; no retry once cancelled; tools run once after the draft. S4 wording "dos eventos de intento" is met as started + retrying for the two attempts. Suite 302 passed.
- L6 (2026-12-30) T3: migration 0007 rebuilds workflow_runs with 'interrupted' in its CHECK through batch copy_from, copying workflow_events aside and restoring them in the same transaction because the drop cascades; adds run_checkpoints. Downgrade maps interrupted to failed. Test compares every run and event row both ways and runs PRAGMA foreign_key_check. Suite 303 passed.
- L7 (2026-12-30) T4: executor takes finished results and an on_result hook; copy-review and graphs checkpoint each final step and reuse checkpoints (copy-review also restores the draft's text_stats for the reviewer). Startup marks running runs interrupted with a workflow 'interrupted' event; GET/list show interrupted runs with checkpointed steps and provider 'unknown' until they finish. Resume endpoints for copy-review and saved graphs (graph resumes on its start version, 409 if that version is gone); claim is a status-guarded UPDATE so concurrent resumes give 202 + 409; create-reel has no resume route (404). RDD assessment deferred to the end of the feature so the target does not go stale. Suite 312 passed.
- L8 (2026-12-30) T5: api.ts adds interrupted/retrying/resumed, step usage, openai-compatible provider and resumeRun; RunMonitor shows an 'Run interrupted' alert and a Resume button, then follows the run again through a remounted card (the set-state-in-effect lint rule ruled out resetting inside useFollowRun); token usage per step; Control Center opens ?run=<id>; the dashboard links interrupted runs to it. Saved-graph runs resume through the API only (the editor has no run history). Tests written alongside the code, not RED first. Frontend 48 tests, lint, tsc, build pass.
- L9 (2026-12-30) T6: README "Use other local model servers" and "Resume an interrupted workflow", DEVELOPMENT_STATUS Phase 13, ADR 0010 (with the LangGraph evaluation). Acceptance with a real server in temp dirs and a fake OpenAI-compatible server on 127.0.0.1:18234: providers and models listed; uninterrupted run saves tokens; kill -9 during the reviewer then restart gives `interrupted` with the copywriter checkpoint; two simultaneous resumes gave 202 + 409, only the reviewer was called again, and the final steps equal the uninterrupted run; reviewer failing once with max_retries 2 completes with started, retrying, completed; a non-loopback URL stops startup (exit 3) with the message; real backend/data unchanged. Harness finding: the first attempt killed `uv` and left the server orphaned; the second server ran its startup sweep before failing to bind and marked the live run interrupted, which is the documented single-process limit (now spelled out in the ADR). .env.example was not updated (reading it was denied); the variables are documented in the README. Backend 312 passed; frontend 48 passed, lint, tsc, build.
- L10 (2026-12-30) Independent verifier: S1–S6 PASS, no blockers (312 passed; 8 parallel resumes gave one 202 and seven 409; 400-run/2409-event migration row-identical both ways; 30 URL forms checked against the loopback guard). Fixed A1: a failed 0007 left `_workflow_events_0007` behind (SQLite DDL outlives the rollback here) and blocked every retry; now dropped first. Fixed A2: resume reused cancelled/skipped/failed checkpoints; it now reuses completed steps only. Both pinned by tests (RED observed with the app changes stashed). Advisories kept: 127.0.0.0/8 and `localhost` by name are trusted, newlines in a URL are stripped by urlsplit (still loopback), port 0 / zone ids fail later as provider errors, `.env.example` not updated. Verifier scratch removed. Suite 316 passed.
- L11 (2026-12-30) Native review (user granted) over 74e583a..83af928, lenses risk, resilience, reliability: approved with zero findings, acknowledged, authority burned (lineage review-df5c825e79230c02).
