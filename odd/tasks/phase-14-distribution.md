# Phase 14: Optimization and distribution

Objective: open ORKESTRAI with one command from one loopback server, back up and restore its data safely, and base any performance change on measurements.
Branch: feat/distribution · Delivery: ask-on-risk · Runners: `uv run --locked pytest` (backend), `npm test` / lint / tsc / build (frontend).

## Specs

Approved scope (proposal accepted with "si", 2026-12-31). Acceptance criteria quoted verbatim from the approved proposal:

- S1 Frontend served from FastAPI: a new root app mounts the current API at `/api` and the `frontend/dist` build at `/`; client routes such as `/control` or `/calendar` return `index.html`. The development mode (`uvicorn app.main:app` + Vite) stays unchanged.
  - "Después de instalar, `python -m app.launcher` sirve la UI en `http://127.0.0.1:8000/` y la API en `/api`. Recargar `/control` funciona."
- S2 Local launcher `uv run --locked python -m app.launcher`: starts the server on `127.0.0.1:8000`, opens the browser (except with `--no-browser`), warns when the frontend build is missing, rejects any non-loopback `--host`.
  - "`--host 0.0.0.0` es rechazado."
- S3 Simplified install `scripts/install.sh`: checks Python, uv and Node versions; runs `uv sync --locked`, `npm ci` and `npm run build` (frontend and remotion-studio); installs nothing globally and stops with a clear message when something is missing.
  - "`install.sh` en un clon limpio, en un directorio temporal, termina con todo construido. Si falta un requisito, frena con un mensaje claro."
- S4 Backups `python -m app.backup create | list | restore`: consistent database copy with the SQLite backup API (works with the server running), plus `config/` (agents, teams, workflows) and `clients/`, into a dated archive in `backend/data/backups/`. Video productions excluded by default, included with `--include-productions`. Restore refuses while the server runs, requires `--confirm`, and backs up the current state before overwriting anything.
  - "`backup create` con el servidor corriendo genera un archivo que restaura una base idéntica."
  - "`restore` con el servidor activo se niega. Sin `--confirm` no toca nada. Con `--confirm` restaura y deja un respaldo del estado anterior."
- S5 Performance, measure first: a benchmark script measures listings, events and SSE with thousands of runs in a temporary database; decisions follow the numbers (probably an index on `workflow_runs (workflow_id, status)` in migration `0008`, plus gzip and long cache for hashed assets).
  - "El benchmark registra los números de antes y después de cada optimización."
- S6 Tauri evaluation as an ADR only, based on official documentation (Rust, Python sidecar, binary signing, size). Not implemented.
  - "El ADR de Tauri cita sus fuentes."
- S7 Docs: `docs/INSTALL.md` (install, open, back up, restore, update), README, DEVELOPMENT_STATUS.
  - "Todos los tests siguen pasando."
- No new dependencies; zero cost; everything local.

## Tasks

- [x] T1 S1 root app `app/serve.py`: API at `/api`, SPA fallback, hashed asset cache · inline · 6f29cb6
- [x] T2 S2 launcher `app/launcher.py` · inline · 6f29cb6
- [x] T3 S4 backup create/list/restore with a server lock · inline · Risk item 1 (own commit) · fa6d586 (RED: restore succeeded while a server ran when the lifespan lock was removed)
- [x] T4 S5 benchmark, then measured optimizations · inline · Risk item 1 (migration 0008, index only) · 3511f5d
- [x] T5 S3 `scripts/install.sh` · inline · Risk item 5 · f8ffd56
- [x] T6 S6/S7 ADR 0011, INSTALL.md, README, DEVELOPMENT_STATUS · inline · ff267f6

## Log

- L1 (2026-12-30) User: "arma fase 14". (2026-12-31) User approved the proposal: "si".
- L2 Decisions: the restore refuses while the server runs by trying an exclusive `flock` on `data/server.lock`, which every server holds shared for its lifetime (released by the OS when the process dies, so kill -9 leaves no stale lock); servers still coexist as before. The database is restored through the SQLite backup API into the live file, so stale WAL files never apply to the restored data. The launcher exits with a clear message when `frontend/dist` is missing rather than serving an API without UI. The benchmark lives in `backend/scripts/benchmark.py` (not root `scripts/`) so it runs with the backend environment.
- L3 Benchmark (`uv run --locked python -m scripts.benchmark`, 10,000 runs, 120,000 events, medians of 15): before the index, list copy-review runs 31.15 ms, run detail 0.62 ms, run events 0.97 ms, finished-run event stream 1.85 ms, a client's create-reel runs (storage) 18.77 ms; query plan `SCAN workflow_runs USING INDEX sqlite_autoindex_workflow_runs_1`. Candidate indexes at the storage level (copy-review / create-reel+client / other): none 19.04/21.43/21.82 ms; (workflow_id, status) 11.53/10.43/9.45; (workflow_id, run_id) 10.78/10.46/10.64; (workflow_id, client_id, run_id) 9.73/9.84/9.00. Chose (workflow_id, run_id): it serves the run_id order with or without a client filter. After migration 0008: list copy-review runs 24.44 ms, client create-reel runs 10.06 ms, plan `SEARCH workflow_runs USING INDEX ix_workflow_runs_workflow_id_run_id (workflow_id=?)`; detail/events/stream unchanged (already primary-key reads).
- L4 Gzip rejected by measurement: the main bundle is 397.5 KB raw / 121.5 KB gzip, but Starlette's GZipMiddleware compresses per request at level 9, 12.7 ms for that file, while loopback transfers the difference in well under a millisecond. Hashed assets already get a one-year immutable cache, so they load once.
- L5 Acceptance E2E in a fresh clone (scratchpad, own `backend/data`): `bash scripts/install.sh` exit 0 (uv sync, frontend npm ci + build, remotion-studio npm ci). Launcher: `--host 0.0.0.0` exit 2 with the loopback message; with `--no-browser --port 8765`, `/`, `/control`, `/calendar` → 200 index.html, `/api/health` → `{"status":"ok"}`, `/api/nope` and `/assets/nope.js` → 404, hashed JS → `cache-control: public, max-age=31536000, immutable`. After a background copy-review run: `backup create` with the server running exit 0; `restore --confirm` while running → "ORKESTRAI is running. Stop the server before restoring a backup." exit 1; after stopping and adding a run (2 runs), `restore` without `--confirm` exit 1 and unchanged; with `--confirm` exit 0, 1 run, and a `-before-restore.zip` archive. The real `backend/data` was untouched.
- L6 Checks: backend 379 passed, ruff check and format clean; frontend 48 tests passed (no frontend source changed). Tauri facts come from the v2.tauri.app pages cited in ADR 0011.
- L7 Independent verifier: S1-S3, S5-S7 PASS; S4 FAIL on blocker B1 — a forged archive entry `data/runs//<absolute path>` passed `entry_section` (PurePosixPath collapses `//`) and `replace_folder` wrote to the absolute path. Advisories: A1 a restore failing half way left mixed data with a raw traceback; A2 `install.sh` run through a symlink cannot find the repo root (not fixed, minor); A3 ADR wording on remotion-studio; A4 untested edge cases. Fix (one correction batch, this commit): raw-part validation rejects empty, `.` and `..` parts; `replace_folder` refuses any destination outside its folder; a failure after the before-restore backup becomes "The restore stopped half way: ..." with the command that restores the before-restore archive. RED: 4 new tests failed; GREEN: backend 383 passed, ruff clean. Recheck of B1 with the verifier's own probe: `doubleslash -> BackupError ... unexpected entry`, `EVIL exists: False`.
- L8 Native review (RDD, consent "granted" via option 1), lineage review-9beac5f0cd797f3d over c429f31..a0d9a70, lenses risk/resilience/reliability: approved and acknowledged (authority burned). One non-blocking advisory, R3-manifest-shape (backend/app/backup.py:198-201): a manifest without a `database` key, or with non-string section items, ends in a raw KeyError/TypeError instead of "Not an ORKESTRAI backup"; only malformed archives are affected. Left as follow-up work.
