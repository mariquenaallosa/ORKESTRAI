# ADR 0008: Templates, formats, and media in the create-reel workflow

- Status: Accepted
- Date: 2026-12-28

## Context

Phase 11 of the master plan asks for templates, motion graphics, subtitles,
audio, adaptations, campaigns, multiple productions, and previews. The master
plan also requires preserving original files, verifying music rights, and
never building shell commands from untrusted input.

## Decision

- Keep one create-reel workflow and extend its brief. Every new field is
  optional, so the minimal brief and old runs behave as before. The brief is
  stored without default values, so no migration is needed and campaigns are
  read from it.
- Templates are Remotion compositions validated twice: by the backend brief
  and by the adapter's request parser. A composition reads its size, frame
  rate, and length from the request through `calculateMetadata`.
- Logos and music are referenced by file name inside the client's own asset
  folder; symbolic links are refused. The render copies them into a temporary
  `publicDir` that Remotion bundles, and removes it afterwards, so the original
  files are only read.
- Music needs the exact confirmation "Tengo los derechos de uso de este audio",
  stored with the run. The `normalize_audio` tool writes a new -14 LUFS WAV in
  the run folder with FFmpeg `loudnorm`, trimmed to the video length, and
  every format of the run reuses it.
- Several formats render sequentially in one run. One format keeps the
  original `render` and `verify` steps and file names; several use
  `render-<format>` and `verify-<format>`, and a failed format skips only its
  own check.
- Previews use the adapter's `still` mode (`renderStill`) and share the single
  render slot, so a preview and a render never run Chrome at the same time.

## Consequences

- No new dependencies, and FFmpeg and Node still run from fixed argument lists.
- Each format runs a full bundle and render, so a four-format run takes about
  four times as long as one.
- Captions are typed or uploaded; speech-to-text is left for later.
- Clients without logos or music in their assets can still render; the options
  stay empty on the Creative page.
