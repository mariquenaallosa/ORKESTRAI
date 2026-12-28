# Phase 7 — Audiovisual production

Objective: generate the first video from an ORKESTRAI workflow (Aldisco 15 s reel, 1080×1920) with real render progress and a preview.
Branch: `feat/audiovisual`. Delivery: ask-on-risk. Runners: pytest (backend), vitest (frontend), node --test (remotion-studio).

## Specs

- S1 `remotion-studio/` npm project, Remotion 4.0.551, composition `AldiscoReel` 1080×1920, 30 fps, 15 s; title and subtitle props; slogan «Lo viejo sí funciona.»; no logo, no music.
- S2 Node render adapter: JSON on stdin, validated input, `@remotion/renderer` render, JSON Lines events with real progress, result or error, clear exit codes, cancellable.
- S3 Python adapter `app/render.py`: argument list (no shell), parses events, timeout, kills the process on cancel, one render at a time.
- S4 Tools `probe_media` and `make_thumbnail` (FFprobe/FFmpeg) with permissions, restricted to run files; `remotion_render` registered with its permission.
- S5 `video-producer` profile, `aldisco-reel` skill, `create-reel` workflow (render, then verify + thumbnail).
- S6 Migration 0003 adds event progress; videos under `backend/data/productions/<run_id>/`; create-reel endpoints (start, detail, events, stream, cancel) and a file endpoint by known name only.
- S7 Frontend Creative page: form, real progress bar, events, video preview, thumbnail, technical data.
- Acceptance: "Desde el panel se lanza `create-reel` y se genera un MP4 de 1080×1920, 30 fps y unos 15 segundos. Lo confirma FFprobe." / progress from Remotion / cancel kills the render and run is `cancelled` / render error is a step failure / preview, thumbnail and data shown / all tests, lint, typecheck, build pass, locks in sync / README, DEVELOPMENT_STATUS, ADR 0004 updated.

## Tasks

- T1 S1-S2 remotion-studio + render adapter — inline — done (typecheck, 4 node tests, real render + SIGTERM cancel exit 3)
- T2 S3-S6 backend — inline — done (RED: import error; GREEN 99 passed, ruff clean, 0003 up/down/up)
- T3 S7 frontend Creative page — inline — done (15 tests, lint, typecheck, build; RED not observed before writing)
- T4 docs + E2E real render — inline — done (E2E via Vite proxy: 26 s render, 1080×1920 30 fps 15 s h264, Range 206, 409, cancel → cancelled, no partial file/orphans; browser UI check unavailable: Chrome extension not connected)
- T5 independent verifier — delegated (high-risk: subprocess security, concurrency, migration) — done: no blockers, S1-S3/S5-S7 PASS, S4 PARTIAL (directory not pinned); 4 nits fixed with tests (group kill after exit, directory pinned to productions, symlink refusal, no files while running) → 104 passed; real render re-checked 23.4 s

## Log

- L1 (2026-12-27) "dale, armá la propuesta de la Fase 7" → proposal; (2026-12-28) user: "si" (approves, including Remotion install, Chrome Headless Shell download and Remotion license).
- L2 (2026-12-28) Remotion sends a usage event to remotion.pro when any licenseKey (even "free-license") is passed; none is passed. FFmpeg 6.1 `-n` exits 0 when refusing to overwrite; explicit existence check added.
