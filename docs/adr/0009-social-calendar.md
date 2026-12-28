# ADR 0009: Social calendar with human approval and a simulated publisher

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 12 of the master plan asks for a content calendar with approvals,
scheduling, official integrations, and history. The master plan forbids
publishing during the first tests and using real credentials, and requires
human approval before anything is published.

## Decision

- Posts and their events are stored in SQLite (`social_posts` and
  `social_post_events`, migration `0006`). Times are stored as UTC ISO strings
  with seconds, so text order is time order.
- A post moves `draft → pending_approval → approved → scheduled → published |
  failed`, or ends `rejected` or `cancelled`. Every change is one transaction
  that updates the row only if its version is still the one read, and records
  an event with the actor (`user`, `scheduler`, or `publisher`) and reason.
- Only the HTTP API, used by a person, submits, approves, rejects, edits, or
  cancels. Approval needs a name and `"confirm": true`; rejection needs a
  reason; cancellation needs `"confirm": true`. Edits carry the version the
  person read, and an approved post that changes needs a new approval.
- The scheduler runs in the server's lifespan every 30 seconds. It claims each
  due approved post with the same version-guarded update (`approved →
  scheduled`), so overlapping cycles publish a post once, and then calls the
  post's publisher in a worker thread. At startup, posts left `scheduled` are
  marked failed instead of being retried, because the network may already have
  received them.
- Publishers implement one `publish(post)` method. Only `SimulatedPublisher`
  is registered; it opens no connection and returns a result marked as not
  published. `meta`, `tiktok`, and `youtube` are known names that are refused
  as not configured.
- Accounts must be listed in the client's profile, and attached media must be
  a video of a completed create-reel run of the same client, so files and
  accounts never cross clients.

## Consequences

- No new dependencies; the calendar uses `Intl` for dates.
- Real integrations can be added as new publishers later, with their own
  credentials kept out of the frontend and out of SSE events.
- A failed post must be edited, which sends it back through approval, before
  it can be published again.
- The scheduler checks every 30 seconds, so a post goes out up to 30 seconds
  after its time.
