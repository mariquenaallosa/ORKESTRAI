# Phase 8 — Multi-client system

Objective: independent clients with brand profiles, assets and isolated productions; Aldisco is the first client.
Branch: `feat/multi-client`. Delivery: ask-on-risk. Runners: pytest (backend), vitest (frontend), node --test (remotion-studio).

## Specs

- S1 Clients live in `clients/<id>/` with `client.yaml` (name, activity, colors, fonts, audience, tone, slogans, restrictions, social) and `brand.md`; the id is a validated slug. API `GET /clients`, `GET /clients/{id}`, `POST /clients`, `PUT /clients/{id}` with strict validation.
- S2 Assets in `clients/<id>/assets/{logos,fonts,photos,videos,audio}/`: list and upload; extension allowlist, size limit, never overwrite (preserve originals); `assets/` git-ignored; uploads via `python-multipart`.
- S3 Aldisco `client.yaml` from master plan §25 verbatim; `aldisco-reel` skill becomes generic `brand-reel` using the active client's brand; no invented logos or dates.
- S4 Productions under `data/productions/<client_id>/<run_id>/`; `workflow_runs.client_id` (Alembic 0004, old runs `NULL`); path validation per client in `_media_path` and the file download; a run of one client cannot read another's files.
- S5 Create-reel brief requires `client_id`; backend passes the client's validated palette and slogan to the Remotion adapter; the composition no longer hardcodes Aldisco's palette.
- S6 Isolation tests between two clients (paths, files, listings, agent context).
- S7 Frontend "Clients" page (list, detail, edit profile, assets and upload); client selector in Creative.
- Acceptance: "Aldisco y un segundo cliente de prueba producen reels en carpetas separadas, y ninguno puede leer ni listar lo del otro." / malicious id or file name (`../`, symlinks) rejected with 4xx / reel uses the `client.yaml` palette and slogan, never «Más música. Menos ruido» / backend, frontend and remotion-studio checks pass, with a real end-to-end render.

## Tasks

- T1 S1-S3 clients, brand profiles, assets, Aldisco — inline — pending
- T2 S4-S6 isolated productions, migration 0004, brand-driven reel — inline — pending
- T3 S7 frontend Clients page + Creative selector — inline — pending
- T4 docs (README, DEVELOPMENT_STATUS, ADR 0005) + real E2E render — inline — pending
- T5 independent verifier — delegated (high-risk: migration item 1, path isolation/upload item 2) — pending

## Log

- L1 (2026-12-28) "arma fase 8" → proposal; user: "Si" (approves the proposal including `python-multipart` for uploads).
