# ADR 0005: Multi-client workspaces and isolation

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 8 of the master plan asks for client administration, brand profiles,
assets, Aldisco as the first client, isolated productions, and verified
permissions. The plan says agents receive only the active client's context,
files and information must never mix between clients, and isolation must be
enforced in code with path validation, not by agent instructions.

## Decision

- Store each client as files in `clients/<id>/`: `client.yaml` for the
  structured profile and `brand.md` for the agent guide, like skills and agent
  profiles. Assets go in `assets/<kind>/` and are not tracked by git.
- A client id matches `^[a-z0-9][a-z0-9-]{0,39}$`. Every path is built from a
  validated id, a known asset kind, and a checked file name, then resolved and
  required to stay directly under its root. Symbolic links for client folders,
  asset folders, profile files, and production folders are refused.
- Uploads are written with exclusive creation, so an existing file is never
  replaced, and a partial file is removed when the size limit is exceeded.
- Forbidden slogans are part of the profile and checked when it is saved, so a
  client's restriction is enforced by validation.
- Productions live in `productions/<client_id>/<run_id>/`. Media tools accept
  only a directory exactly two levels under the productions root with a valid
  client id. Runs store `client_id` (migration `0004`); reel listings and file
  downloads require `client_id` and compare it with the stored one.
- The render receives only the active client's colors and first slogan. The
  composition holds no client data.
- Migration `0004` drops the column in place on downgrade. Batch mode would
  copy and drop `workflow_runs`, and with foreign keys on, that deletes every
  run's events.

## Consequences

- Clients are easy to review and back up, and edits outside the panel take
  effect without a restart.
- There is no authentication yet, so isolation separates requests that name a
  client, not users. A user who knows another client's id can request it.
- Reel detail, events, and cancel stay keyed by the random run id.
- Runs saved before Phase 8 have no client and do not appear in reel listings.
- Symlink checks run before files are created, so someone with write access to
  the data folders could still swap a folder for a link in between. The API
  alone cannot do this.
- Downgrading migration `0004` needs SQLite 3.35 or later.
