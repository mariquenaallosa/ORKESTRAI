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
the same artifact format. Cloud providers and workflow orchestration are not
implemented.
