# ADR 0006: Agent administration from the panel

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 9 of the master plan asks to create, edit, and duplicate agents from the
interface, select models, assign skills and tools, configure permissions, and
create teams. Section 11 lists the fields an agent needs and warns that a YAML
file alone does not make a working agent. Section 13 asks for one working
provider at first and a model per agent.

## Decision

- Keep one YAML file per agent in `backend/config/agents/`. New fields are
  optional with defaults, so existing files stay valid and remain easy to
  review in git.
- Each save first archives the previous file, unchanged, as
  `history/<id>/v<N>.yaml` with exclusive creation, then replaces the profile
  atomically. The two steps are not one transaction: if the second fails, a
  retry keeps the identical archive and saves again. Files are written with
  mode 0644, like the tracked ones. The client
  sends the version it edited; a different saved version returns `409`, so two
  editors cannot silently overwrite each other. Saves run one at a time in the
  process.
- Validation is shared with startup: unknown skills, tools, or permissions are
  refused before anything is written. Permissions must be ones some tool
  requires.
- Workflow agents cannot be disabled through the API, and the server refuses
  to start if one is disabled by hand.
- The provider is chosen per agent from `simulated` and `ollama`. The model is
  validated text passed to the provider; ORKESTRAI does not query Ollama for
  installed models. `ORKESTRAI_PROVIDER=ollama` stays a global override.
- Teams are YAML files in `backend/config/teams/` that name existing agents.
  They do not execute.
- Symbolic links for profile files, the history folder, team files, and the
  teams folder are refused.

## Consequences

- Agents and their history can be reviewed, diffed, and restored with normal
  file tools.
- Anyone who can reach the API can grant an agent tools and permissions. The
  server stays on loopback, and every change is archived.
- A new agent is configuration until a workflow uses it; the UI says so.
- Retries are stored but not applied yet.
- Version history grows without limit; old versions are small text files.
