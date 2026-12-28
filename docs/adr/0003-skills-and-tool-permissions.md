# ADR 0003: Skills, agent profiles, and tool permissions

- Status: Accepted
- Date: 2026-12-27

## Context

The master plan asks for a skill registry based on `SKILL.md`, per-agent
configuration validated with Pydantic, a tool registry, and permissions the
engine enforces. It also says models must not be assumed to discover skills on
their own, skills must not widen their own permissions, and agents must not run
arbitrary commands.

## Decision

- Keep runtime skills in `skills/` at the repository root, separate from the
  coding agent's skills in `.atl/`. A skill is front matter (`name`,
  `description`) plus instructions. Other front matter keys are ignored, so a
  skill can only add text.
- Report invalid skills through `GET /skills` instead of failing, because a
  skill directory may be edited by hand.
- Describe agents in YAML profiles in `backend/config/agents/`. Profiles forbid
  unknown fields and must reference existing skills and tools. The server
  validates them at startup and fails fast, including when a workflow agent
  has no profile.
- Define tools in code with input and output models, required permissions, and
  a timeout. Authorization needs both the tool in the profile's `tools` and
  every required permission granted in `permissions`.
- The workflow loads each step's skills explicitly and calls tools on the
  agent's behalf. The model does not choose tools yet.
- Record skills on `started` events and tool use as `tool_*` events. Migration
  `0002` adds nullable `skills` and `tool` columns, so existing events load
  unchanged.
- A denied or failed tool does not fail its step. The step records the denial
  and continues without the tool output. A step cancelled while drafting does
  not use tools.

## Consequences

- Run results and events gain fields and statuses. Existing fields keep their
  meaning, and runs saved before this change load with empty `skills` and
  `tools`.
- Skills and profiles are read once per process, so edits need a restart.
- Installing external skills, MCP servers, and model-driven tool calling remain
  future work and will need their own review.
