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
them as not found; they are not resumed. (Phase 13 marks them `interrupted`
and adds resume.)

## Phase 5: Frontend

`frontend/` is a React single-page app built with Vite, TypeScript, Tailwind
CSS, shadcn/ui, React Router, and TanStack Query. During development the Vite
server listens on `127.0.0.1:5173` and forwards `/api/*` to the backend at
`127.0.0.1:8000`, so the backend needs no CORS settings and was not changed.

- **Dashboard** shows whether the backend is online, the registered agents, and
  the finished copy-review runs.
- **Control Center** starts a background copy-review run, shows its events as
  they arrive, can cancel it, and shows each step's output when it finishes.

The event stream client reads the SSE endpoint with `fetch`. It reconnects with
`Last-Event-ID` when the server closes the stream before the run finishes,
ignores events it has already received, and stops once the run detail is
available. If the run never records an event, it gives up after about 10
seconds.

The app lists runs finished in the current database only. It does not show
standalone copywriter runs, and FastAPI does not serve the built files yet.
ESLint requires TypeScript 6.0, so the frontend pins `typescript@~6.0`.

## Phase 6: Skills and tools

Agent skills live in `skills/<id>/SKILL.md` and agent profiles in
`backend/config/agents/*.yaml`, both validated with Pydantic. The skill
registry reports invalid skills without failing, while an invalid profile, one
that assigns an unknown skill or tool, or a missing profile for a workflow
agent stops the server at startup.

The tool registry has one pure tool, `text_stats`. The engine allows a tool
only when the agent's profile lists it and grants its permissions, and records
`tool_completed`, `tool_denied`, or `tool_failed` events. Copy-review steps
load their skills into the Ollama system prompt, the copywriter step uses
`text_stats`, and the reviewer receives the statistics. Run results list each
step's skills and tool uses. Migration `0002` adds the `skills` and `tool`
event columns; existing runs and events are kept. See
[ADR 0003](adr/0003-skills-and-tool-permissions.md).

The API adds `/skills`, `/skills/{id}`, `/tools`, and `/agent-profiles`, and the
frontend adds a Skills page. External skills, MCP servers, model-driven tool
calling, and editing profiles from the UI are not supported yet.

## Phase 7: Audiovisual production

`remotion-studio/` holds a Remotion 4 project with the `AldiscoReel`
composition: 1080×1920, 30 fps, 15 seconds, with a title, a subtitle, an
animated record, and the slogan "Lo viejo sí funciona.". It has no logo and no
music. A Node render adapter reads a JSON request on stdin, renders with
`@remotion/renderer`, and writes JSON Lines events with Remotion's real
progress. It can be cancelled with `SIGTERM`.

The backend starts the adapter from a fixed argument list, never through a
shell, follows its events, and stops it on cancellation or after 10 minutes.
Only one render runs at a time. The `create-reel` workflow has a `render` step
and a `verify` step, both run by the `video-producer` agent with the
`aldisco-reel` skill. `verify` checks the format with the new `probe_media`
tool (FFprobe) and saves a thumbnail with `make_thumbnail` (FFmpeg). Migration
`0003` stores progress on events. Videos are saved under
`backend/data/productions/<run_id>/` and served only by known file name. See
[ADR 0004](adr/0004-video-rendering.md).

The frontend adds a Creative page with a progress bar, the event list, the
video preview, the thumbnail, and the technical data. The first real render
took about 26 seconds on a 16-core machine once Chrome Headless Shell was
downloaded.

Not included yet: remocn, which could not be found on npm; the Remotion Player
in the panel; other formats; subtitles and Whisper; audio; and the Aldisco
logo.

## Phase 8: Multi-client system

Each client has a folder in `clients/<id>/` with a validated `client.yaml`
brand profile, a `brand.md` guide for agents, and `assets/` by kind. The API
lists, creates, reads, and updates clients, and lists and uploads assets with
an extension allowlist, a 200 MB limit, and no overwrites. Ids, kinds, and file
names are checked before a path is built, and symbolic links are refused.

Aldisco is the first client, with the activity, tone, slogans, and
restrictions from the master plan. A slogan that matches a forbidden one, such
as «Más música. Menos ruido», is refused. Its colors are the provisional
ORKESTRAI palette, because the master plan defines none for Aldisco.

The composition is now the generic `BrandReel`, and the `aldisco-reel` skill is
now `brand-reel`. A reel brief names its client; the render receives only that
client's colors and first slogan. Productions are saved under
`backend/data/productions/<client_id>/<run_id>/`, and migration `0004` stores
each run's client. Reel listings and files are served only for the run's own
client. See [ADR 0005](adr/0005-multi-client-isolation.md).

The frontend adds a Clients page to edit profiles and upload assets, and a
client selector on the Creative page.

Not included yet: authentication, so isolation is between requests that name
a client, not between users; deleting clients or assets; using assets such as
logos or fonts in renders; per-client credentials and social accounts beyond
their handles.

## Phase 9: Agent administration

Agent profiles gain a description, instructions, provider, model, limits,
status, and version; the three existing profiles load unchanged. The API
creates, reads, edits, and duplicates agents and lists their versions. Each
save archives the previous file in `backend/config/agents/history/<id>/`,
checks the edited version against the saved one, validates skills, tools, and
permissions, and reloads the catalog without a restart. A workflow agent
cannot be disabled.

Copy-review now calls each step's own provider with its model, instructions,
and timeout; `ORKESTRAI_PROVIDER=ollama` remains a global override. Teams group
existing agents in `backend/config/teams/`. The frontend adds an Agents page
with the editor, version history, duplication, and teams. See
[ADR 0006](adr/0006-agent-administration.md).

Not included yet: applying retries, deleting agents or teams, restoring an old
version from the UI, running a team, listing models installed in Ollama, wiring
new agents into workflows, and authentication for configuration changes.

## Phase 10: Visual workflow editor

Workflow graphs of agent nodes are saved as versioned YAML in
`backend/config/workflows/`. `POST /workflows/validate` lists every graph
error, and invalid graphs are never saved or run. A saved graph runs on the
same engine, events, stream, and cancellation as the built-in workflows; each
node runs its agent's profile with the brief and its dependencies' outputs.
Migration `0005` stores the workflow version each run started with. Step names
in events are now validated ids, so graph nodes can name their own steps.

The frontend adds a Workflows page built with React Flow (`@xyflow/react`): a
palette, connections, validation, saving, duplication, and runs with live node
states. Copy-review and create-reel appear as read-only graphs. See
[ADR 0007](adr/0007-visual-workflow-editor.md).

Not included yet: condition, approval, parallel, wait, subworkflow, and tool
nodes; running nodes in parallel; retries; templates; import and export;
loops; tools and client context in saved graphs; deleting workflows.

## Phase 11: Advanced creative production

The create-reel workflow gains the `TitleCard` and `LowerThird` templates
next to `BrandReel`, four formats (1080×1920, 1080×1350, 1080×1080,
1920×1080), and a configurable duration and frame rate. A client logo can be
faded in over any template, captions can be typed or read from an `.srt` file
and are burned in, and a music track from the client's assets can play with
volume and fade once the user confirms "Tengo los derechos de uso de este
audio". The new `normalize_audio` tool writes a -14 LUFS copy of the track,
and verification checks the audio stream. One run can render several formats
in sequence, and an optional campaign groups productions on the Creative page.
`POST /creative/preview` renders one frame as PNG without making the video.
No migration was needed: the new choices live in the stored brief. See
[ADR 0008](adr/0008-creative-production.md).

Not included yet: speech-to-text captions (Faster-Whisper), importing or
cutting video, transitions, music visualizers, codec and bitrate controls, and
an in-browser player.

## Phase 12: Social calendar

A new Calendar page plans client posts by month or week, filtered by client
and network. Posts live in two new tables (migration `0006`) with their full
history: who changed them, when, from which status to which, and why, also
streamed over SSE. Only a person approves a post, with their name and a
confirmation; rejecting needs a reason, and editing an approved post sends it
back for approval. A scheduler in the backend claims due approved posts every
30 seconds, once each even when cycles overlap, and hands them to a publisher.
The only publisher is simulated and never leaves the machine; Meta, TikTok,
and YouTube are registered but refused as not configured. Only a video from a
finished production of the same client can be attached. See
[ADR 0009](adr/0009-social-calendar.md).

Not included yet: real Meta, TikTok, and YouTube integrations (they need
credentials and explicit authorization), per-network text and media rules,
automatic retries, recurring posts, and drag and drop in the calendar.

## Phase 13: Providers, checkpoints, and recovery

Providers are now a registry (`backend/app/providers.py`): the simulator,
Ollama, and a new `openai-compatible` adapter for local servers such as LM
Studio. Base URLs are configurable but must be loopback, or the server does
not start. `GET /providers` and `GET /providers/{id}/models` list them and
their models, and steps record the token counts a provider reports. An
agent's `max_retries` now retries provider errors, with a `retrying` event per
retry.

Each finished step is saved as a checkpoint (migration `0007`, which also adds
the `interrupted` run status). At startup, runs left `running` become
`interrupted`, and copy-review and saved workflows can be resumed: only the
steps that had not completed run again. The Control Center shows interrupted runs with a
Resume button. See [ADR 0010](adr/0010-providers-and-recovery.md).

Not included yet: cloud providers (they need credentials and explicit
authorization), token streaming, MCP servers and model-driven tool calling,
parallel and conditional nodes, resuming create-reel runs, resuming a saved
workflow from the editor, and recovery across several server processes.

## Phase 14: Optimization and distribution

`bash scripts/install.sh` checks uv, Python 3.12, Node.js, and npm, then
installs everything inside the checkout and builds the frontend.
`python -m app.launcher` serves the built frontend and the API (under `/api`)
from one server on loopback and opens the browser; it refuses hosts off
loopback. The development setup with Vite is unchanged.

`python -m app.backup create | list | restore` backs up the database (with
SQLite's backup API, safe while the server runs), `config/`, `clients/`, and
copywriter results, and optionally rendered videos. A restore refuses while a
server holds the server lock, needs `--confirm`, and backs up the current state
first. See [Install and run ORKESTRAI](INSTALL.md).

A benchmark (`backend/scripts/benchmark.py`) measured run listings with 10,000
runs; migration `0008` adds an index that halves their database time. Gzip was
measured and left out: on loopback it costs more than it saves. Packaging with
Tauri was evaluated, not built. See [ADR 0011](adr/0011-distribution.md).

Not included yet: a desktop app or installer packages, Windows support for
restores, scheduled or off-machine backups, and backup encryption.

