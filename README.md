# ORKESTRAI

A local-first platform for building and supervising AI agent workflows.

**Developed by Mariquena Allosa**

## Engineering overview

ORKESTRAI is a personal engineering project exploring local AI orchestration, reproducible workflows and human supervision. Its default simulated provider lets developers exercise the workflow without an LLM or API key.

- **Orchestration:** dependency validation, scheduling, execution and supervision of agent tasks.
- **Model adapters:** simulated, Ollama and local OpenAI-compatible providers.
- **Observability:** persistent run and step events, resumable Server-Sent Events and cancellation.
- **Storage:** SQLite, SQLAlchemy and Alembic migrations.
- **Interface:** React, TypeScript, Vite and a workflow control center.
- **Engineering practices:** automated tests, linting, type checks and documented architecture decisions.

```mermaid
flowchart LR
    UI[React control center] --> API[FastAPI]
    API --> O[Workflow orchestrator]
    O --> P[Local model adapters]
    O --> S[(SQLite run history)]
    S --> E[SSE event stream]
    E --> UI
```

Start with the [installation guide](docs/INSTALL.md), then explore the [development status](docs/DEVELOPMENT_STATUS.md) and [architecture decision records](docs/adr/). This is a local-first project, not a claim of a hosted production service.


## Install and open ORKESTRAI

To use ORKESTRAI, install it once and open it with one command:

```sh
bash scripts/install.sh
cd backend
uv run --locked python -m app.launcher
```

The launcher serves the built frontend at `http://127.0.0.1:8000/` and the API
under `http://127.0.0.1:8000/api/`. In that mode, add `/api` to the API URLs in
this README, for example `http://127.0.0.1:8000/api/health`. See
[Install and run ORKESTRAI](docs/INSTALL.md) for options, backups, restores,
and updates.

The sections below describe the development setup, with the API at the root of
port 8000 and the Vite dev server on port 5173.

## Run the backend

Requires Python 3.12 and uv. From the repository root:

```sh
cd backend
uv sync --locked
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- [Health endpoint](http://127.0.0.1:8000/health): returns `{"status":"ok"}` when the API is running. It does not check a database or model provider.
- [Swagger UI](http://127.0.0.1:8000/docs): open `GET /health`, then select **Try it out** and **Execute**. Swagger UI uses CDN assets by default.
- [OpenAPI schema](http://127.0.0.1:8000/openapi.json): the machine-readable API contract Swagger UI displays.

The first dependency sync can require network access. The health endpoint itself does not need an internet connection.

## Run the frontend

Requires Node.js 22.22, 24.15, or 26 and newer, plus npm. Start the backend first, then from the
repository root:

```sh
cd frontend
npm ci
npm run dev
```

Open [the dashboard](http://127.0.0.1:5173). The Vite server listens on
loopback only and forwards `/api/*` requests to the backend at
`http://127.0.0.1:8000`. Use **Control Center** to start a copy-review run,
watch its events, cancel it, and read the result. Use **Creative** to render a
reel (see [Render a reel](#render-a-reel)).

The first `npm ci` downloads packages from the npm registry.

## Run the checks

From `backend/`:

```sh
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

To measure run listings, event reads, and event streams on a throwaway
database with 10,000 runs (nothing in `data/` is touched):

```sh
uv run --locked python -m scripts.benchmark
```

From `frontend/`:

```sh
npm run lint
npm run typecheck
npm test
npm run build
```

From `remotion-studio/`:

```sh
npm run typecheck
npm test
```

See [development status](docs/DEVELOPMENT_STATUS.md) for the current scope.

## Try the simulated copywriter

In Swagger UI, use `GET /agents` to list the locally registered agents and their providers.
Then try `POST /agents/copywriter/runs` with:

```json
{"brief": "Write a launch post for a coffee subscription."}
```

A valid brief produces HTTP `201` and a fixed sample draft labeled `simulated`.
An empty or whitespace-only brief produces `422` and saves nothing.
Each successful run saves one JSON artifact in `backend/data/runs/` with the brief,
draft, run ID, and completion event. This directory is ignored by Git. Use
non-sensitive sample briefs if other people have access to the machine.

The adapter does not call a model, use credentials, or send data externally.

## Use the local Ollama provider

Start Ollama on the same machine and check that `ollama list` includes
`llama3.2:3b`, the default model. An agent profile can name another model
(see [Agents and teams](#agents-and-teams)); pull it with Ollama first. The
adapter calls `http://127.0.0.1:11434` unless `ORKESTRAI_OLLAMA_URL` names
another loopback address (see
[Use other local model servers](#use-other-local-model-servers)); it does not
pull models or require an API key.

From `backend/`, copy the tracked example to a local `.env` if you do not
already have one, then start the API:

```sh
test -e .env || cp .env.example .env
uv run --locked --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Keep local settings in `.env` (ignored by Git), not in the example.

`GET /agents` now shows `ollama`. Send the same copywriter request as above:
the brief goes to the local Ollama service and the generated draft is saved
locally. If generation fails, the API returns `502` and saves no result.
Set `ORKESTRAI_PROVIDER=simulated` in `.env` and restart to use the simulator.

## Use other local model servers

Agent profiles choose one of three providers: `simulated` (the default),
`ollama`, or `openai-compatible`. The last one talks to any local server with
an OpenAI-style chat API, such as LM Studio, llama.cpp, or vLLM, through
`POST /v1/chat/completions`. It needs a `model` in the agent profile. Use the
model names your server lists.

Each provider reads its base URL from the environment:

| Provider | Variable | Default |
| --- | --- | --- |
| `ollama` | `ORKESTRAI_OLLAMA_URL` | `http://127.0.0.1:11434` |
| `openai-compatible` | `ORKESTRAI_OPENAI_COMPATIBLE_URL` | `http://127.0.0.1:1234` |

Only loopback `http` URLs with a port are accepted (`127.0.0.1`, `::1`, or
`localhost`), with no path, query, or credentials. With any other URL the
server refuses to start, so prompts and project data never leave the machine.
No API keys are used.

```sh
curl http://127.0.0.1:8000/providers
curl http://127.0.0.1:8000/providers/openai-compatible/models
```

`GET /providers/{id}/models` asks the local server for its models: `404` for an
unknown provider, `422` for a base URL that is not loopback, and `502` when the
server does not answer.

When a provider reports token counts, each step of a run includes them as
`usage` (`prompt_tokens`, `completion_tokens`). Steps without counts have no
`usage` field.

An agent's `limits.max_retries` repeats a step's provider call after a
provider error, up to that many times. Each retry records a `retrying` event
with `reason: "provider_error"`. Tools run once, after the call succeeds, and a
cancelled run does not retry.

## Try the copy-and-review workflow

Use `POST /workflows/copy-review/runs` in Swagger with the same brief as for
the copywriter. The copywriter produces a draft, then the workflow passes
that draft and its brief to the reviewer. The reviewer is only exposed as a
workflow step; the standalone copywriter endpoint is unchanged.

- `201`: every required step completed. Their outputs are in `steps`.
- `502`: a step failed. If the copywriter failed, the reviewer is marked
  `skipped`. If the reviewer failed, the completed draft is still included.

Both outcomes are saved in the local SQLite database
`backend/data/orkestrai.db`. The server creates it and applies its Alembic
migrations on first use; no separate command is needed. A result is saved in
one transaction, so a failed write never leaves a partial result. Without
Ollama enabled, both steps return labeled sample text.

To apply the migrations by hand, run `uv run alembic upgrade head` from
`backend/`. Add `--sql` to print the SQL without touching the database.

To retrieve a saved run, use `GET /workflows/copy-review/runs/{run_id}` in
Swagger with the ID returned by the POST. It returns the stored status and
step outputs without rerunning the workflow. A missing run returns `404`;
an invalid UUID returns `422`.

Use `GET /workflows/copy-review/runs` to list saved runs by ID, status, and
provider. The list is ordered by run ID and does not include briefs or step
outputs. Use the detail endpoint to read those outputs. If nothing has been
saved yet, the list is empty.

Each workflow also records step events in the same database, as the steps
execute. The log
includes UTC timestamps and the `started`, `completed`, `failed`, or
`skipped` state; provider failures use the reason `provider_error`. A
`started` event lists the skills the step loaded. Tool events use
`tool_completed`, `tool_denied`, or `tool_failed` with the tool ID, and a
denial gives the reason `not_assigned` or `missing_permission`. The log
does not store briefs or generated text.

Use `GET /workflows/copy-review/runs/{run_id}/events` to read the recorded
timeline in order without rerunning the workflow. If the run has no events,
it returns `404`. Runs saved as JSON files before the SQLite migration are not
imported. This endpoint returns a snapshot, not a live stream.

Use `POST /workflows/copy-review/runs/background` with the same brief to
receive `202` and a `run_id` before the workflow executes. Poll the events
endpoint with this ID; it may return `404` until the first event is written.
The detail endpoint returns the result once it is saved. The original POST
still waits for the result. Background runs are not queued durably and are
not resumed after a server restart.

If a background run cannot save its result, the detail endpoint returns
`500` with `Workflow result could not be saved.` when the server can record
that failure in the database. If storage also prevents recording it, the
server logs the error with the run ID and the detail endpoint may still return
`404`.

### Stream workflow events

To follow a background run live, use its `run_id` with the SSE endpoint:

```sh
curl -N "http://127.0.0.1:8000/workflows/copy-review/runs/${RUN_ID}/events/stream"
```

Each message contains one complete step event as JSON in `data:`. IDs start
at 1 and follow the log order. To reconnect without replaying events you
already processed, send `Last-Event-ID` with the last processed ID; only
later events are sent. Omit the header (or use `0`) to replay from the
beginning. Invalid run IDs or cursors return `422`.

For a run you just started, retry `404` briefly with backoff: the event log
may not exist yet. Do not retry an unknown run indefinitely. New events are
pushed as soon as they are saved, without polling. The stream ends after
draining events once the result or storage failure is recorded, or after a
30-second window. A closed stream alone does not
mean the run completed: check the run detail endpoint and reconnect with
the last processed ID if needed. The JSON snapshot at `/events` is unchanged.

### Cancel a background workflow

Send `POST /workflows/copy-review/runs/{run_id}/cancel` to request
cancellation. It returns `202` while the run is active, including for
repeated requests. Once cancellation has settled, it returns `200` without
changing the saved result. A run that already finished normally or failed
returns `409`, and an unknown run returns `404`.

If the workflow has not started, neither step runs. An in-flight call is
not interrupted: its result is discarded when it returns, and subsequent
steps are skipped. Completed step outputs are preserved. The saved run
reports `cancelled`, and the event log and SSE stream end with a
`step: "workflow"`, `status: "cancelled"` event. Cancellation is supported
only for background runs in a single server process, not across restarts
or multiple workers.

### Resume an interrupted workflow

Each step is saved as soon as it finishes. When the server starts, runs still
marked `running` were stopped by a crash or restart: they become `interrupted`
and their event log gains a `step: "workflow"`, `status: "interrupted"` event.
`GET` on an interrupted run returns its saved steps, with provider `unknown`
until it finishes.

```sh
curl -X POST http://127.0.0.1:8000/workflows/copy-review/runs/$RUN_ID/resume
```

Resume returns `202` and runs only the steps that had not completed, reusing
the completed ones (a cancelled, skipped, or failed step runs again); the event log continues with a `resumed` event. Saved
workflows resume with `POST /workflows/{workflow_id}/runs/{run_id}/resume`,
on the workflow version the run started with (`409` if that version is gone).
A run that is not interrupted returns `409`, and only one of two simultaneous
resumes succeeds. Create-reel runs are marked `interrupted` but cannot be
resumed. In the frontend, the dashboard links interrupted runs to the Control
Center, which shows a Resume button.

Recovery assumes one server process per database.

## Skills, tools, and agent profiles

Skills for the agents that run inside ORKESTRAI live in `skills/`, one
directory per skill with a `SKILL.md` file. The file starts with YAML front
matter that has a `name` matching the directory and a `description`, followed
by the instructions. Other front matter keys are ignored, so a skill cannot
grant itself tools or permissions. Symbolic links inside `skills/` are
followed, so only add skills you have reviewed. The skills in `.atl/` belong to the coding
agent that develops ORKESTRAI and are not loaded.

Agent profiles live in `backend/config/agents/`, one YAML file per agent named
after its `id`. Each profile lists its `skills`, its `tools`, and its
`permissions`. The server refuses to start when a profile has unknown fields,
assigns a skill, tool, or permission that does not exist, or is missing or
disabled for a workflow agent. Profiles saved through the API take effect
immediately; restart the server after editing skills or profile files by hand.

Tools are defined in code in `backend/app/tools.py`:

| Tool | What it does | Permissions |
| --- | --- | --- |
| `text_stats` | Counts words, characters, and lines. | `analyze_text` |
| `remotion_render` | Renders the reel with Remotion. It runs only through the create-reel workflow. | `render_video` |
| `probe_media` | Reads a video's size, frame rate, duration, and codec with FFprobe. | `read_media` |
| `make_thumbnail` | Saves one frame of a video as a JPEG with FFmpeg. | `read_media`, `write_media` |

An agent can use a tool only when its profile lists the tool and grants every
permission the tool needs. Agents cannot run shell commands. The media tools
work only inside a run directory under
`backend/data/productions/<client_id>/<run_id>/`, take plain file names, refuse
symbolic links, and never overwrite a file.

In the copy-review workflow, each step loads its profile's skills. With
Ollama, the skill instructions are added to the step's system prompt. After
the draft, the workflow calls `text_stats` for the copywriter and gives the
result to the reviewer. Each step in the run result lists its `skills` and its
`tools`, with each tool's status and output. If the tool is denied, the run
continues without the statistics.

- `GET /skills` lists the valid skills and reports invalid ones in `issues`.
- `GET /skills/{id}` returns a skill's instructions. Unknown IDs return `404`.
- `GET /tools` lists each tool with its permissions, time limit, and schemas.
- `GET /agent-profiles` lists the agent profiles.

The **Skills** page in the frontend lists the skills, the agents that use
them, and their instructions as plain text.

## Agents and teams

A profile can also set a `description`, `instructions` added to the agent's
system prompt, a `provider` (`simulated` or `ollama`), a `model` (empty uses
the provider's default), `limits` (`max_retries` from 0 to 5 and
`timeout_seconds` from 1 to 3600), a `status` (`active` or `disabled`), and a
`version`. Profiles without these fields keep their previous behavior.

In copy-review, the copywriter and the reviewer each call their own provider
with their own model, instructions, and timeout. `ORKESTRAI_PROVIDER=ollama`
still switches every agent to Ollama. A run whose steps use different
providers reports `mixed`. Retries are saved but not applied yet, and the
single-agent `POST /agents/copywriter/runs` endpoint still uses the default
model.

| Endpoint | Purpose |
| --- | --- |
| `GET /agent-profiles/{id}` | Read one agent. |
| `POST /agent-profiles` | Create an agent at version 1. Returns `409` if the id exists. |
| `PUT /agent-profiles/{id}` | Save a new version. Send the `version` you loaded; returns `409` if it changed. |
| `POST /agent-profiles/{id}/duplicate` | Copy an agent to a new `id`, with an optional `name`. |
| `GET /agent-profiles/{id}/versions` | List archived versions, oldest first. |
| `GET /workflow-agents` | List the agents each workflow runs. |
| `GET /teams` | List teams and report invalid team files in `issues`. |
| `GET /teams/{id}` | Read one team. |
| `POST /teams` | Create a team of existing agents. |
| `PUT /teams/{id}` | Replace a team. The id cannot change. |

Each save archives the previous file as
`backend/config/agents/history/<id>/v<N>.yaml` and reloads the catalog. Unknown
skills, tools, or permissions return `422` and leave the file unchanged. An
agent that a workflow runs cannot be disabled (`409`). A new agent is
configuration only until a workflow uses it. Teams live in
`backend/config/teams/<id>.yaml`; they group agents and do not run.

Anyone who can reach the API can change which tools an agent may use, so keep
the server on loopback. The **Agents** page edits, creates, and duplicates
agents, shows their version history, and manages teams.

## Workflow editor

Workflow graphs live in `backend/config/workflows/<id>.yaml`. Each graph has a
name, a description, agent nodes with their canvas position, and edges. An
edge from `a` to `b` makes `b` wait for `a` and receive its output. Each save
archives the previous file in `history/<id>/v<N>.yaml`, like agent profiles.

| Endpoint | Purpose |
| --- | --- |
| `POST /workflows/validate` | Check a graph and list every error. |
| `GET /workflow-definitions` | List built-in and saved workflows, and report invalid files in `issues`. |
| `GET /workflow-definitions/{id}` | Read a graph. Built-in workflows are returned as read-only graphs. |
| `POST /workflow-definitions` | Save a new graph at version 1. |
| `PUT /workflow-definitions/{id}` | Save a new version. Send the `version` you loaded; returns `409` if it changed. |
| `POST /workflow-definitions/{id}/duplicate` | Copy a saved or built-in graph to a new `id`. |
| `GET /workflow-definitions/{id}/versions` | List archived versions, oldest first. |
| `POST /workflows/{id}/runs/background` | Run a saved graph with `{"brief": "..."}`. |
| `GET /workflows/{id}/runs` | List the graph's finished runs. |
| `GET /workflows/{id}/runs/{run_id}` | Read a finished run, with the `workflow_version` it ran. |
| `POST /workflows/{id}/runs/{run_id}/cancel` | Cancel a running graph. |
| `GET /workflows/{id}/runs/{run_id}/events` and `/events/stream` | Read or stream the run's events. |

Validation reports unknown or disabled agents, repeated node ids, edges to
missing nodes, repeated edges, cycles, an empty graph, and graphs with more
than 50 nodes. The ids `copy-review`, `create-reel`, `validate`, and `history`
are reserved, and no node may be called `workflow`. Invalid graphs are never
saved, and a graph that became invalid, for example because an agent was
disabled, does not run (`422`).

Each node runs its agent's provider, model, instructions, and skills. Its
prompt is the brief followed by the output of each node it depends on. With
the simulated provider a node returns `Sample output from <agent> (not
AI-generated).` Nodes run one at a time in dependency order; when a node
fails, the nodes after it are skipped. Nodes do not use tools or client
context yet.

The **Workflows** page draws graphs with React Flow. Add agents from the
palette, connect them on the canvas or with the dependency form, remove nodes
and edges, validate, save, duplicate, and run with a brief. During a run each
node shows its state from the event stream. Built-in workflows are read-only;
copy-review can run from the page, and reels run from the Creative page.

## Clients

Each client has its own folder in `clients/<id>/`:

- `client.yaml` holds the brand profile: name, activity, colors, fonts,
  audience, tone, slogans, forbidden slogans, restrictions, and social
  accounts. A profile is refused when one of its slogans matches a forbidden
  slogan, ignoring case, accents, and punctuation.
- `brand.md` is the brand guide for agents.
- `assets/{logos,fonts,photos,videos,audio}/` holds the client's media. It is
  not tracked by git.

The id is lowercase letters, digits, and dashes, up to 40 characters. Aldisco
is the first client. Its texts come from the master plan; its colors are the
provisional ORKESTRAI palette until the brand's own colors are approved.

| Endpoint | Purpose |
| --- | --- |
| `GET /clients` | List valid clients and report invalid profiles in `issues`. |
| `GET /clients/{id}` | Read a client's profile and brand guide. |
| `POST /clients` | Create a client. Returns `409` if the id exists. |
| `PUT /clients/{id}` | Replace a client's profile and brand guide. The id cannot change. |
| `GET /clients/{id}/assets` | List the client's assets with their kind and size. |
| `POST /clients/{id}/assets/{kind}` | Upload one file as multipart field `file`. |

Uploads accept only known extensions for each kind, up to 200 MB, and never
replace an existing file: a second upload with the same name returns `409`.
Client ids, asset kinds, and file names are checked before any path is built,
and symbolic links are refused, so no request can reach another client's
folder. The **Clients** page lists clients, edits or creates a profile, and
lists and uploads assets.

## Render a reel

The create-reel workflow renders client videos with
[Remotion](https://www.remotion.dev), checks each one with FFprobe, and saves a
thumbnail with FFmpeg. Every video uses the colors of the client's profile.

- **Templates**: `BrandReel` (spinning record, title, subtitle, and the
  client's first slogan), `TitleCard` (title and text), and `LowerThird` (name
  and role over the brand background).
- **Formats**: `9x16` (1080×1920), `4x5` (1080×1350), `1x1` (1080×1080), and
  `16x9` (1920×1080), at 24, 25, or 30 fps, from 5 to 60 seconds. The default
  is one 15-second 1080×1920 video at 30 fps.
- **Logo**: a file from the client's `assets/logos/`, faded and scaled in. The
  image itself is not changed.
- **Captions**: timed lines, typed or read from an `.srt` file, burned into
  the video.
- **Music**: a track from the client's `assets/audio/`, with volume and fade.
  It requires the confirmation `"Tengo los derechos de uso de este audio"`,
  which is saved with the run. The track is normalized to -14 LUFS into a new
  file first, and verification fails if the video has no audio stream.
- **Several formats per run**: they render one after another, and a failed
  format does not stop the others.
- **Campaign**: an optional name that groups productions on the Creative page.
- **Preview**: one frame as PNG, without rendering the video.

Selected logos and tracks are copied to a temporary folder for each render and
the client's original files are only read.

Requirements:

- FFmpeg and FFprobe on the `PATH`.
- Node.js and the packages in `remotion-studio/`:

  ```sh
  cd remotion-studio
  npm ci
  ```

  The first render downloads Chrome Headless Shell into
  `remotion-studio/node_modules/.remotion/` (about 240 MB on disk). Later
  renders work offline.

- A Remotion license that covers your use. Remotion is free for individuals,
  companies with up to three employees, non-profits, and evaluation; other
  companies need a [company license](https://www.remotion.dev/license). The
  render passes no license key, so Remotion sends no usage data.

From the **Creative** page, choose a client, a template, the formats, and the
optional logo, music, captions, and campaign, then select **Preview** or
**Render reel**. The bar shows the progress Remotion reports. When the render
finishes, the page shows each format's video, thumbnail, and technical data.
The **Productions** list shows the client's finished runs by campaign.

A run with one format writes `reel.mp4` and `thumbnail.jpg` to
`backend/data/productions/<client_id>/<run_id>/`, with steps `render` and
`verify`. A run with several formats writes `reel-<format>.mp4` and
`thumbnail-<format>.jpg`, with steps `render-<format>` and `verify-<format>`.
Music adds `music.wav`, the normalized track. Only one render or preview runs
at a time; another request returns `409`. A render that takes more than 10
minutes is stopped.

| Endpoint | Purpose |
| --- | --- |
| `GET /creative/templates` | List the templates, formats, frame rates, and duration limits. |
| `POST /creative/captions/parse` | Read an uploaded `.srt` file (UTF-8, up to 100 KB) into captions, or return `422` naming the caption that is wrong. |
| `POST /creative/preview` | Render one frame as PNG with `{"brief": {...}, "format": "1x1", "seconds": 3}`. `format` defaults to the brief's first format. Returns `502` when the frame cannot be rendered. |
| `POST /workflows/create-reel/runs/background` | Start a render. Only `client_id` and `title` are required; see the brief below. Returns `202` and the `run_id`, `404` for an unknown client, or `422` for an invalid brief or a logo or track the client does not have. |
| `GET /workflows/create-reel/runs?client_id={id}` | List one client's finished reel runs with their title, campaign, and formats. The `client_id` is required. |
| `GET /workflows/create-reel/runs/{run_id}` | Read a finished run. Returns `404` while it is running. |
| `GET /workflows/create-reel/runs/{run_id}/events` and `.../events/stream` | Read or stream the run's events, including `progress` events with a value from 0 to 1. |
| `POST /workflows/create-reel/runs/{run_id}/cancel` | Stop the render. The run ends as `cancelled` and no partial video is kept. |
| `GET /workflows/create-reel/runs/{run_id}/files/{name}?client_id={id}` | Download a video or thumbnail once the run has finished. Any other name, or another client's id, returns `404`. |

A full brief:

```json
{
  "client_id": "aldisco",
  "title": "Summer Session",
  "subtitle": "Vinyl culture",
  "template": "BrandReel",
  "formats": ["9x16", "1x1"],
  "fps": 30,
  "duration_seconds": 15,
  "campaign": "Summer",
  "logo": "logo.png",
  "captions": [{"start": 0.5, "end": 3, "text": "First line"}],
  "music": {
    "file": "track.mp3",
    "volume": 0.8,
    "fade_seconds": 1,
    "rights_confirmation": "Tengo los derechos de uso de este audio"
  }
}
```

`TitleCard` uses `text` (up to 200 characters) and `LowerThird` uses `name`
(required) and `role`. Captions must not overlap and must end within the video;
at most 200 are allowed, with up to 120 characters each.

To work on the composition, run `npm run studio` in `remotion-studio/`. To
render without the backend, pipe a request to the adapter:

```sh
echo '{"composition":"BrandReel","output":"'"$PWD"'/out/reel.mp4","props":{"title":"Aldisco","subtitle":"","slogan":"Lo viejo sí funciona.","colors":{"background":"#10141D","surface":"#1A2230","primary":"#8798FF","accent":"#61DAFB","text":"#E8EDF5","muted":"#94A3B8"}}}' | npm run --silent render
```

The request also takes `format`, `fps`, `durationSeconds`, and a `publicDir`
folder for the `logo` and `music` files named in `props`, plus `captions`. With
`"mode": "still"`, a `.png` output, and a `frame` number, it renders one frame
instead of the video.

The adapter writes one JSON event per line and exits with `0` when the video is
ready, `1` when the render fails, `2` for an invalid request, and `3` when it is
cancelled with `SIGTERM`.

## Plan social posts

The Calendar page plans posts for a client's social accounts by month or week.
A post names a network and account from the client's profile `social` list,
its text (up to 2,200 characters), a date and time, and optionally a video
from one of the client's finished productions.

Nothing is published without a person:

1. A new post is a **draft**. Submitting it makes it **pending approval**.
2. A person approves it with their name and an explicit confirmation, or
   rejects it with a reason. Agents and workflows cannot approve.
3. Editing an approved post sends it back to pending approval. Editing a
   rejected or failed post returns it to draft. Cancelling needs confirmation
   and is final.
4. Every 30 seconds the backend claims approved posts whose time has come and
   hands each one to its publisher exactly once. The post ends **published**
   or **failed**. A post that was being published when the server stopped is
   marked failed at the next start, not retried.

The only publisher is `simulated`: it never leaves this machine and saves a
result marked "Simulated: not published". `meta`, `tiktok`, and `youtube` are
refused with "The meta publisher is not configured." until real integrations
are added with credentials and explicit authorization.

```sh
curl -s -X POST http://127.0.0.1:8000/social/posts \
  -H 'Content-Type: application/json' \
  -d '{"client_id":"aldisco","network":"Instagram","account":"@handle","text":"Sesión del viernes.","scheduled_at":"2027-01-08T21:00:00-03:00"}'
curl -s -X POST http://127.0.0.1:8000/social/posts/<post_id>/submit
curl -s -X POST http://127.0.0.1:8000/social/posts/<post_id>/approve \
  -H 'Content-Type: application/json' -d '{"approved_by":"Your Name","confirm":true}'
```

The account must exist in the client's profile first. Times need a time zone
and are stored in UTC. `GET /social/posts?client_id=aldisco&start=…&end=…`
lists posts in time order, `PUT /social/posts/<post_id>` edits one with the
`version` you read (an older version gets `409`), `POST …/reject` takes
`{"reason": "…"}`, `POST …/cancel` takes `{"confirm": true}`, and
`GET …/history` and `GET …/history/stream` return every change with who made
it, when, and why.
