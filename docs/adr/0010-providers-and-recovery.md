# ADR 0010: Local provider registry, checkpoints, and run recovery

- Status: Accepted
- Date: 2026-12-30

## Context

Phase 13 of the master plan lists additional providers, Ollama, local
models, LangGraph, MCP, advanced workflows, checkpoints, and recovery. Before
this phase, providers were string literals checked with `if` at each call
site. Ollama's address was fixed, and no token counts were recorded. A run's
steps were saved only when the whole run ended, so a run that a restart
stopped stayed `running` forever, and `max_retries` was stored but never
used.

AGENTS.md forbids sending project data off the machine without authorization,
and the master plan forbids unauthorized costs and real credentials in early
tests.

## Decision

- **Provider registry.** `backend/app/providers.py` defines a `ModelProvider`
  protocol and registers `ollama` and `openai-compatible`.
  - `openai-compatible` uses the OpenAI-style `POST /v1/chat/completions` and
    `GET /v1/models` that LM Studio, llama.cpp, and vLLM serve.
  - The simulator stays at each call site, because each step has its own
    canned output.
  - Both adapters use `http.client`, so no dependency was added.
- **Loopback only.** Base URLs come from `ORKESTRAI_OLLAMA_URL` and
  `ORKESTRAI_OPENAI_COMPATIBLE_URL` and must be `http` on a loopback host,
  with a port and no path, query, or credentials.
  - Startup fails on any other URL.
  - The models endpoint answers `422`, and a step that calls the provider
    fails without opening a connection.
- **Token usage.** Usage is stored on the step, not on events, which have no
  column for it. It is omitted when the provider reports none, so steps that
  do not use a model keep their shape.
- **Retries.**
  - `max_retries` repeats only the provider call. Tools run once, after the
    call succeeds.
  - A cancelled run does not retry.
  - Each retry records a `retrying` event.
- **Checkpoints.** The executor accepts finished results and reports each
  final task result. Copy-review and saved graphs save every final step in
  `run_checkpoints`.
- **Migration `0007`.**
  - It adds `interrupted` to the run status check. SQLite cannot change a
    CHECK in place, so the table is rebuilt.
  - Rebuilding `workflow_runs` drops it, and with foreign keys on that
    cascades to `workflow_events`. The migration therefore copies the events
    aside and restores them in the same transaction.
  - The downgrade turns `interrupted` runs into `failed` ones.
- **Recovery.**
  - At startup, every `running` run becomes `interrupted`, with a run-level
    `interrupted` event.
  - Resume claims the run with an UPDATE guarded by `status = 'interrupted'`,
    so only one of two simultaneous requests wins. It then runs the workflow
    with the completed checkpoints; cancelled, skipped, or failed steps run
    again.
  - Migration `0007` drops a leftover events backup table before creating it,
    because SQLite can keep that CREATE TABLE after a failed attempt.
  - Saved graphs resume on the version their run started with.
  - Create-reel runs are not resumed, because a render writes files that a
    partial run may have left half written.
- **LangGraph** is not adopted. ADR 0001 chose an own engine. Checkpoints and
  resume fit in it with a few dozen lines, whereas LangGraph would bring a
  second execution model, its own checkpointer, and a dependency.
- **Deferred.** MCP, parallel and conditional nodes, cloud providers, and
  token streaming are left for later phases.

## Consequences

- New local providers are one class in the registry plus their tests.
- An interrupted run is visible and recoverable instead of stuck.
- A run can be resumed only on its own workflow's URL.
- Recovery assumes one server process per database. With several workers, a
  starting process would mark another worker's live runs as interrupted. This
  includes a second server that fails to bind because the port is taken:
  uvicorn runs the startup hook before it binds, as the Phase 13 acceptance
  test showed.
- An interrupted run reports provider `unknown` until it finishes, because
  the provider is recorded when the run ends.
- A step that was running when the process died runs again on resume. If it
  had a side effect outside the database, that effect can repeat.
