# ADR 0004: Video rendering with Remotion

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 7 of the master plan asks for the first video generated from a workflow,
with real progress, a preview, FFmpeg and FFprobe, and a Python to Node.js
adapter. The plan also says not to build shell commands from untrusted input,
to control exit codes and cancellation, to limit concurrent renders, to
preserve original files, and not to send project data off the machine without
authorization.

## Decision

- Keep the compositions in a separate npm project, `remotion-studio/`, pinned to
  Remotion 4.0.551. Remotion has its own license: it is free for individuals,
  companies with up to three employees, non-profits, and evaluation, and
  larger companies need a paid license. The owner confirmed the license covers
  this use before installation.
- Render through a Node adapter that reads one JSON request on stdin and writes
  JSON Lines events on stdout: `stage`, `progress`, `completed`, `cancelled`,
  and `error`. Exit codes are `0` done, `1` failed, `2` invalid request, and `3`
  cancelled. Remotion's logs go to stderr so they never mix with events.
- Progress comes from `renderMedia`'s `onProgress` and is sent once per whole
  percentage. It is stored on `progress` events through migration `0003`.
- Pass no `licenseKey` to `renderMedia`. With a key, including
  `"free-license"`, Remotion sends a usage event to remotion.pro; without one it
  only logs a warning.
- Start the adapter from a fixed argument list in its own process session. On
  cancellation or timeout, send `SIGTERM`, wait, then kill the process group so
  no browser is left behind. Also kill the group when the adapter exits, so a
  leftover child cannot hold its output open. Remove a partial video.
- Expose the render to profiles as the `remotion_render` tool for
  authorization only; it has no inline runner because it needs progress and
  cancellation. FFprobe and FFmpeg run as normal tools with timeouts. They
  work only in a run directory directly under `backend/data/productions/`,
  accept only plain file names, and refuse symbolic links. Files are served
  only by known name and only after the run has finished.
- Allow one render at a time at the API, which returns `409` for another.
- Never overwrite files: the adapter renders with `overwrite: false`, the
  backend refuses an existing output, and `make_thumbnail` refuses an existing
  thumbnail because FFmpeg 6.1 exits with `0` when `-n` stops it.

## Consequences

- Rendering needs Node.js, the `remotion-studio` packages, FFmpeg, and a
  one-time Chrome Headless Shell download.
- Events and step names gain values (`progress`, `render`, `verify`,
  `render_error`), and tool outputs may contain floats and strings. Existing
  fields keep their meaning.
- Copy-review endpoints now ignore runs from other workflows.
- remocn was not added because no package with that name could be verified.
