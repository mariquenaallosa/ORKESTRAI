# Development status

## Phase 1: Local API

FastAPI, Uvicorn, and a tested `GET /health` endpoint are available. The health
endpoint reports API liveness only.

## Phase 2: Simulated copywriter

The API accepts a non-blank brief, calls a simulated provider, and returns a
fixed draft explicitly labeled as simulated. Successful runs keep the brief,
result, and completion event in a local JSON artifact. See the
[README](../README.md#try-the-simulated-copywriter) to try it.

A live provider, an agent registry, and workflow orchestration are not
implemented. Live provider integration requires separate authorization.
