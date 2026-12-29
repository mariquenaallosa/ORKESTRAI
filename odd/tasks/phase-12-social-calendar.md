# Phase 12 — Social networks

Objective: plan client posts in a calendar, approve them by a human, and publish them at the scheduled time through a publisher interface whose only implementation is simulated.
Branch: feat/social-calendar. Delivery: ask-on-risk. Runners: `uv run --locked pytest|ruff`, frontend `npm run lint|typecheck|test|build`.

## Specs

Master plan "FASE 12 — Redes sociales" (verbatim): "Calendario.", "Aprobaciones.", "Integraciones oficiales.", "Programación.", "Publicación autorizada.", "Historial." Rules: "No publicar contenido durante las pruebas iniciales.", "No utilizar credenciales reales durante las primeras pruebas.", "Aprobación humana antes de publicar."

- S1 Posts (new table, migration `0006`): client, network, account (from the client's profile `social`), text, optional production and file, scheduled date and time, status. States `draft → pending_approval → approved → scheduled → published | failed`, plus `rejected` and `cancelled`. Only a file of a finished production of the same client can be attached.
- S2 Approvals: only a human endpoint approves or rejects (never an agent or workflow); rejecting requires a reason; editing an approved post returns it to `pending_approval`; irreversible actions require explicit confirmation.
- S3 Calendar: new page with month and week views, client and network filter, create and edit posts. No new dependencies (`Intl`).
- S4 Scheduling: an in-backend loop checks due approved posts every 30 s and hands them to the publisher; each post is claimed once, also across restarts.
- S5 Official integrations: `Publisher` interface with `SimulatedPublisher` (never leaves the machine, stores a result marked "not published"); Meta, TikTok and YouTube registered as not configured — choosing them returns a clear error.
- S6 History: every transition is an auditable event (who, when, from/to, reason), over SSE and in a panel on the page.
- S7 Acceptance: create an Aldisco post with a Phase 11 reel, approve it, see it "published" by the simulator at the scheduled time with full history; without approval, or after editing, it is not published; rejection without reason 422; another client's file 422; two scheduler cycles in parallel publish once; no connection leaves the machine; migration up/down without losing events; all checks pass; independent verifier at the end.

Out of scope: real credentials, OAuth, publishing to real networks, metrics (Analytics), AI Publishing Agent.

## Tasks

- [x] T1 S1,S2,S6 — migration 0006, post storage, CRUD, transitions and history API (inline) — RED 19 failed, GREEN 263 passed — a35860a
- [x] T2 S4,S5 — publishers and scheduler (inline) — RED collection error, GREEN 271 passed — 08ef5d7
- [x] T3 S3,S6 — calendar page with approvals and history panel (inline) — frontend 47 tests, lint, build pass — 1ae33ff
- [x] T4 S7 — docs (README, DEVELOPMENT_STATUS, ADR 0009), acceptance run, independent verifier (items 1 migration, 2 approval guard, 4 scheduler concurrency) — 56e3ba7

Route evidence: units depend on each other (scheduler on storage, frontend on API); no writer trigger; parent writes inline.

## Log

- L1 (2026-12-28) User approved the proposal "¿Aprobás la Fase 12 así, con publicador simulado y las integraciones reales para más adelante, cuando haya credenciales y autorización?" with: "dale"
- L2 (2026-12-28) T1: social posts API with transitions, history and SSE; unknown client on list returns 404 (test fixed: no test-label client in the temp copy). Full suite 263 passed.
- L3 (2026-12-28) T2: publishers (simulated only; meta/tiktok/youtube not configured) and scheduler (claim with version guard and due check, interrupted posts fail at startup, loop in lifespan). Parallel cycles publish once; no socket opened. Native review of a35860a awaits user consent.
- L4 (2026-12-28) T3: CalendarPage (month/week with Intl, client and network filter, create/edit form with production video, submit/approve with name and confirmation, reject with reason, cancel with confirmation, history panel over SSE with reconnect).
- L5 (2026-12-28) T4: README "Plan social posts", DEVELOPMENT_STATUS Phase 12, ADR 0009. Acceptance in temp dirs: real 5 s Aldisco reel rendered, post approved and published by the simulator at its time with history created/submitted/approved/claimed/published; draft and edited posts not published; reject without reason 422; other client's file 422; no outbound connection; client files and real DB untouched. Backend 271, frontend 47, lint, build pass. Independent verifier pending.
- L6 (2026-12-28) Independent verifier: S1–S7 PASS, no blockers. Advisories: media re-check at publish for real publishers, approval has no authentication (loopback only), past times accepted, profile not re-checked after approval, recovery assumes one process, DB error in final transition leaves post scheduled until restart. Its overlap-with-edits and read-then-claim probes added as regression tests; backend 273 passed.
- L7 (2026-12-29) Native review (user granted; the T1-only target went stale, so the review covered the whole branch 6ab8fc5..8186d2a, 25 files, 2882 lines). Lenses risk, resilience, reliability: approved, acknowledged, authority burned (lineage review-62fab17dd9849fc7). Non-blocking advisories: R1 approve endpoint has no authentication; R1 media not re-checked at publish; R4 a failed final transition leaves the post scheduled until restart and aborts the rest of the cycle; R4 usePostHistory stops following after a fetch rejection instead of reconnecting.
