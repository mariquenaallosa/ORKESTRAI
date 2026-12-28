# Phase 9 — Agent administration

Objective: create, edit, duplicate and version agents and teams from the UI; the engine runs the saved configuration.
Branch: feat/agent-admin. Delivery: ask-on-risk. Runners: `uv run pytest`, `uv run ruff check .`, `npm run lint|typecheck|test|build` (frontend), remotion-studio typecheck/test.

## Specs

Master plan "FASE 9 — Administración de agentes" (verbatim): "Crear agentes desde la interfaz.", "Editar configuraciones.", "Duplicar agentes.", "Seleccionar modelos.", "Asignar Skills.", "Asignar herramientas.", "Configurar permisos.", "Crear equipos." Resultado esperado: "Administración visual de agentes."

- S1 Extended profile (§11): description, instructions, provider (`simulated` | `ollama`), model, limits (retries, timeout), status (`active` | `disabled`), version. Validated with Pydantic; still one YAML per agent in `backend/config/agents/`; new fields optional with defaults so the three current YAML files load unchanged.
- S2 Agent API: create, read, edit, duplicate (new id). Each save bumps the version and archives the previous one in `backend/config/agents/history/<id>/v<N>.yaml`; versions can be listed. Saving reloads the catalog without a restart. Validation as at startup: skills and tools must exist, permissions must be known. Disabling an agent a workflow uses returns 409. An invalid save leaves the YAML untouched.
- S3 Engine: copy-review runs the copywriter and reviewer with their profile's provider and model. `ORKESTRAI_PROVIDER=ollama` stays a global override. A new agent is configuration only; the UI warns that no workflow uses it yet.
- S4 Teams: `backend/config/teams/<id>.yaml` with name, description and members (existing agents); API to create and edit. Grouping only, no team execution.
- S5 Frontend: "Agents" page with list, editor (model, skills and tools as checkboxes, permissions, limits, status), duplicate, version history, and a teams section.
- S6 Acceptance: create/edit/duplicate from the panel; changing the copywriter model makes the next run use it (fake provider, no Ollama call); unknown skill/tool or disabling an agent in use gives a clear error and does not touch the YAML; each save leaves the previous version in history; a team groups existing agents; backend, frontend and remotion-studio checks pass; the three current YAML files load with no behavior change.
- S7 Safety: atomic writes, no symlinks, validated ids (same as clients). No new dependencies or migrations; no model listing from Ollama. Independent verifier at the end (permissions and config format are high-risk items 2 and 3).

## Tasks

- [ ] T1 S1,S2 — profile fields, assignment validation, agent admin API + history, test isolation (inline)
- [ ] T2 S3 — per-agent provider/model/instructions in copy-review (inline)
- [ ] T3 S4 — teams store + API (inline)
- [ ] T4 S5 — Agents page (inline)
- [ ] T5 S6,S7 — docs (README, DEVELOPMENT_STATUS, ADR 0006), full checks, independent verifier (inline + verifier)

Route evidence: one coherent feature with dependent units (frontend depends on API), no writer trigger; parent writes inline.

## Log

- L1 (2026-12-28) User approved the Phase 9 proposal: "Si".
