# Phase 11 — Advanced creative production

Objective: templates, motion graphics, subtitles, audio, formats, multi-format runs, campaigns and preview on the real Remotion pipeline.
Branch: feat/creative-production. Delivery: ask-on-risk. Runners: `uv run --locked pytest|ruff`, frontend `npm run lint|typecheck|test|build`, remotion-studio `npm run typecheck|test`.

## Specs

Master plan "FASE 11 — Producción creativa avanzada" (verbatim): "Plantillas.", "Motion graphics.", "Subtítulos.", "Audio.", "Adaptaciones.", "Campañas.", "Producciones múltiples.", "Previsualización."

- S1 Templates: composition catalog BrandReel, TitleCard (title, text, logo), LowerThird (name and role over a brand background); validated in the backend (`app/templates.py`) and in the adapter.
- S2 Motion graphics: animated client logo (fade and scale, image unaltered) chosen from `clients/<id>/assets/logos`, and an animated lower third. Selected assets are copied into a temporary per-render publicDir (`staticFile`); originals stay untouched.
- S3 Subtitles: uploaded `.srt` or typed timed lines, validated (`app/captions.py`) and burned in.
- S4 Audio: optional music track from `assets/audio` with volume and fade; requires the confirmation «Tengo los derechos de uso de este audio», recorded in the run, otherwise 422. Tool `normalize_audio` (FFmpeg loudnorm, -14 LUFS) writes a new file. verify checks an audio stream exists.
- S5 Formats: 1080×1920, 1080×1350, 1080×1080, 1920×1080; configurable duration and fps within limits.
- S6 Multiple productions: several formats per run, steps `render-<format>` and `verify-<format>`, rendered sequentially (MAX_CONCURRENT_RENDERS stays 1). Optional campaign name in the brief; Creative page groups productions by campaign. No migration: everything goes in the brief JSON.
- S7 Preview: adapter `still` mode (renderStill) returns a PNG of the requested frame, shown in the panel, without rendering the video.
- S8 Frontend: Creative page gains template, formats, logo, music + rights checkbox, subtitles, campaign and a "Preview" button; results per format.
- S9 Acceptance: one real Aldisco render in 1080×1920 and 1080×1080 in a single run with logo, .srt subtitles and normalized music; FFprobe confirms each file's size, duration and audio stream. Audio without rights confirmation → 422. Invalid .srt or another client's asset → clear error. Preview returns a PNG without rendering video. Original logo and audio keep the same hash. Old reel runs and the minimal brief still work. All checks pass.

No new dependencies. Out of scope: Faster-Whisper, video import/cutting, transitions, music visualizer, codec/bitrate controls, Remotion Player.

## Tasks

- [x] T1 S1,S5 — templates and formats in adapter and backend brief (inline) — 836d25f — RED observed in remotion-studio (missing videoConfig export); backend tests written alongside
- [x] T2 S2,S3 — logo, lower third, subtitles (inline) — RED observed (adapter: 2 failing; backend: missing app.captions)
- [x] T3 S4 — audio and normalization (inline) — RED observed (adapter 4 failing; backend 8 failing)
- [x] T4 S6 — multiple formats per run and campaigns (inline) — RED observed (4 failing)
- [x] T5 S7,S8 — preview and frontend (inline) — RED observed (adapter 3 failing; backend 3 failing; frontend tests written with the page)
- [x] T6 S9 — docs (README, DEVELOPMENT_STATUS, ADR 0008), full checks, independent verifier (items 3 render contract, 6 media) — f6a14e4 + verifier fixes in the next commit

Route evidence: units depend on each other (backend on adapter protocol, frontend on API); no writer trigger; parent writes inline.

## Log

- L1 (2026-12-28) User approved the proposal "¿Aprobás la Fase 11 así, dejando Faster-Whisper para más adelante?" with: "si"
- L2 T1 assessed: risk medium, review_due false (under_budget), pending boundary 5bc8348. Lower third rendered as its own template; the logo is an overlay on every template, with captions placed between record and title in BrandReel so they never cover the slogan. Real renders of all three templates in 9x16, 4x5, 1x1 and 16x9 checked with FFprobe and frame captures (scratchpad only).
- L3 T2 adb1d81 assessed medium/under_budget. T3: music normalized by `normalize_audio` into the run folder (`music.wav`, trimmed to the video length, loudnorm I=-14 TP=-1.5 LRA=11, PCM WAV), copied into the per-render public folder; `probe_media` now reports `audio_codec` (ToolUse output values may be null; frontend type widened). Real adapter render with music checked: AAC stream present, fade-in measured (-42.6 dB first 0.3 s vs -26 dB mid).
- L4 T3 4081e6f assessed medium/under_budget. T4: a single format keeps steps `render`/`verify` and files `reel.mp4`/`thumbnail.jpg` (old runs and the built-in graph unchanged); several formats use `render-<f>`/`verify-<f>` and `reel-<f>.mp4`/`thumbnail-<f>.jpg`, declared in order so the executor runs them one after another; a failed format skips only its own check. The reel list adds title, campaign and formats read from the stored brief (defaults for old briefs).
- L5 T4 fb39758 assessed medium/under_budget. T5: adapter `mode: "still"` + `frame` uses renderStill; `POST /creative/preview` renders one PNG frame into a temporary folder (no run, no production files, music left out), shares the single render slot (409 while a render runs), 502 on adapter failure. Creative page rebuilt as ReelForm (template, formats, duration, fps, logo, music + rights checkbox, captions typed or from .srt, campaign, preview) plus per-format results and a Productions list grouped by campaign. Validation messages from FastAPI lists are shown only for the creative endpoints, so other pages keep their existing error text.
- L6 T5 967fa16. Acceptance E2E (in-process API with the real Node adapter, temporary database, productions, clients and agents folders; synthetic logo PNG and 30 s tone as Aldisco assets because the repository has none): srt parse 200; invalid srt 422 "Caption 1: invalid time line."; music without rights 422; other client's audio 422 "Music not found for this client: theirs.wav."; preview 200 image/png 722385 bytes in 2.5 s with no production files; run 9x16+1x1 completed in 20 s — reel-9x16.mp4 1080x1920 30/1 15.02 s aac, reel-1x1.mp4 1080x1080 30/1 15.02 s aac, music.wav -14.0 LUFS (source -48.0); minimal brief completed (render/verify, reel.mp4); list shows campaign and formats; original logo and track hashes unchanged.
- L7 Independent verifier: S1–S9 PASS, one low-severity blocker B1 — the adapter counted UTF-16 units while the backend counts characters, so a title of 40 emoji passed the API and failed at render time. Fixed in `boundedText` (counts code points), with RED observed. Advisories fixed in the same batch, each with a RED test: A1 `normalize_audio` refuses a run folder of another client; A3 the caption tag pattern is bounded (a 100 KB hostile line took 1.78 s); A4 `reel_summary` falls back to 9x16 for a stored `formats` that is not a list. Advisories left open: A2 `music.wav` stays in the run folder (not served); A5 the window between checking an asset and copying it (requires write access to the client's assets); A6 LowerThird still requires the production title; A7 Remotion leaves webpack bundle folders in /tmp (predates this phase). The real Aldisco logo and music render waits for the user's assets.
