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

- T1 S1-S3 clients, brand profiles, assets, Aldisco — inline — done 76dfcc8 (RED: import error; GREEN 28 client tests, 132 passed, ruff clean)
- T2 S3-S6 isolated productions, migration 0004, brand-driven reel, `brand-reel` skill — inline — done (RED: ReelBrand import, protocol 'Unknown composition', 0004 missing; GREEN 137 passed, remotion 4 tests + typecheck)
- T3 S7 frontend Clients page + Creative selector — inline — done (RED: 9 failing; GREEN 21 tests, lint, typecheck, build)
- T4 docs (README, DEVELOPMENT_STATUS, ADR 0005) + real E2E render — inline — done (two real renders, 10 s each, 1080×1920 30 fps 15.0 s h264, separate folders, own palette + slogan in frames, cross-client 404, unscoped 422, Range 206, upload 201/409/traversal 422, forbidden slogan 422, README adapter command exit 0)
- T5 independent verifier — delegated (high-risk: migration item 1, path isolation/upload item 2) — done: no blockers, S1-S7 PASS; advisories 1-2 fixed with regression tests (140 passed)

## Log

- L1 (2026-12-28) "arma fase 8" → proposal; user: "Si" (approves the proposal including `python-multipart` for uploads).
- L2 (2026-12-28) §25 defines no Aldisco colors; the reel palette came from the ORKESTRAI interface palette (§27 "provisional"). Kept in `clients/aldisco/client.yaml` marked provisional, to replace once approved.
- L3 (2026-12-28) Migrations run with `PRAGMA foreign_keys=ON`; a batch downgrade of `workflow_runs` copies and drops the table and cascades away every event (scratch check: 0 events left). 0004 downgrade uses native `ALTER TABLE ... DROP COLUMN` (SQLite 3.45); round-trip test keeps runs and events.
- L4 (2026-12-28) Reel listing and file download require `client_id` and check the run's stored client; detail/events/cancel stay keyed by the random run UUID.
- L5 (2026-12-28) Frontend has no formatter config; a default `npx prettier` run reformatted unrelated files. Reverted: untouched files restored from HEAD, edits reapplied to clean files; new files formatted single quotes, no semicolons, width 100. An unrequested change to `errorFrom` (list `detail` messages) was dropped because `ControlCenterPage` pins the generic message.
- L6 (2026-12-28) Verifier advisories: (1) leftover `.brand.md.tmp` symlink made PUT write outside the client → `_write_atomic` uses `mkstemp`; (2) a symlinked run folder was served and accepted by `_media_path` → refused in both. Not fixed, local filesystem access needed: check-then-create window on asset folders (TOCTOU); 0004 downgrade needs SQLite ≥ 3.35. Nits: Windows reserved names accepted; pre-0004 reel runs (NULL client) no longer listed.
