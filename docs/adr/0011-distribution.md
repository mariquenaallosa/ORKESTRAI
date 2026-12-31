# ADR 0011: One loopback server, local backups, and no desktop package yet

- Status: Accepted
- Date: 2026-12-31

## Context

Phase 14 of the master plan lists performance, backups, building the
frontend, serving it from FastAPI, a simpler install, a local launcher, an
evaluation of packaging with Tauri, and install documentation. Before this
phase, using ORKESTRAI meant running two development servers (uvicorn and
Vite), there was no way to back up the data, and no listing had been measured.

## Decision

**One server.** `app/serve.py` builds a root app that mounts the existing API
at `/api` and the built frontend (`frontend/dist`) at `/`. The frontend already
calls `/api`, which Vite's proxy strips in development, so the same build works
in both setups. Paths without a file extension that match no file return
`index.html`, so reloading a client route such as `/control` works; a missing
file such as `/assets/x.js` stays a 404, and unknown `/api` paths stay API
404s. Starlette's `StaticFiles` resolves paths, so files outside the build are
never served. Hashed files under `assets/` get a one-year immutable cache;
everything else is revalidated. The root app runs the API's startup, which a
mounted app would otherwise skip.

**Launcher.** `python -m app.launcher` serves that app with uvicorn on
`127.0.0.1:8000` and opens the browser once `/api/health` answers. ORKESTRAI
has no login, so any `--host` off loopback is refused. Without a frontend
build it stops with a message instead of serving an API with no UI.

**Install.** `scripts/install.sh` checks uv, Python 3.12 (through
`uv python find`, so it never downloads one silently), the Node.js versions
the `engines` fields accept, and npm. It then runs `uv sync --locked`,
`npm ci` and `npm run build` for the frontend, and `npm ci` for the video
studio, inside the checkout. Nothing is installed
globally; a missing FFmpeg is only a note, because only rendering needs it.

**Backups.** `python -m app.backup` writes a zip with a manifest (format,
database revision, folders), a copy of the database made with SQLite's backup
API, and `data/runs`, `config/agents`, `config/teams`, `config/workflows`, and
`clients`. Rendered videos are optional because they are large and can be
rendered again. The backup API gives a consistent copy while a server writes,
so backing up needs no downtime.

A restore validates the whole archive first: the manifest format, a database
revision this code knows, and every entry under a folder the manifest lists,
with no absolute paths, empty or `.` parts, or `..`; no file is ever written outside its folder. It then needs `--confirm`, refuses while a
server runs, and backs up the current state before replacing anything. The
database is restored through the backup API into the live file, so a stale
write-ahead log can never apply to the restored data. Each folder is rebuilt
beside the original and swapped in. The restore as a whole is not atomic: if
it stops half way, it says so and names the before-restore archive that
undoes it.

To know whether a server runs, every server holds `data/server.lock` with a
shared `flock` for its lifetime, and a restore asks for it exclusively without
waiting. The operating system releases the lock when a process ends, even with
`kill -9`, so a crash leaves no stale lock. Several servers can still share a
database, as before.

**Performance.** `backend/scripts/benchmark.py` seeds a throwaway database
with 10,000 runs and 120,000 events. Run details, event lists, and event
streams were already primary-key reads (about 1 to 2 ms). Run listings scanned
the whole table: 31 ms through the API and 19 ms in the database. Migration
`0008` adds an index on `workflow_runs (workflow_id, run_id)`, which serves
both the filter and the `run_id` order; the database time fell to about 10 ms.
Gzip was measured and rejected: compressing the 397 KB main bundle takes about
13 ms per request at Starlette's default level, while loopback moves the
uncompressed bytes in well under a millisecond, and the immutable cache means
the bundle loads once.

**Tauri: evaluated, not adopted.** Packaging ORKESTRAI as a Tauri v2 desktop
app would need:

- A Rust toolchain and, per platform, system libraries: WebKitGTK 4.1 on
  Linux, Xcode or its Command Line Tools on macOS, and the C++ Build Tools
  plus WebView2 on Windows ([prerequisites](https://v2.tauri.app/start/prerequisites/)).
- The FastAPI server as a sidecar: a self-contained executable listed in
  `bundle.externalBin`, one copy per target triple, and a shell-plugin
  capability to spawn it ([sidecar](https://v2.tauri.app/develop/sidecar/)).
  The docs only mention PyInstaller for Python servers. Video rendering would
  also need Node.js, as a second sidecar or as a user install.
- Signing: a paid Apple Developer ID and notarization on macOS
  ([macOS signing](https://v2.tauri.app/distribute/sign/macos/)), a
  code-signing certificate on Windows to avoid SmartScreen warnings and Smart
  App Control blocks ([Windows signing](https://v2.tauri.app/distribute/sign/windows/)),
  and optional GPG signing for AppImages on Linux
  ([Linux signing](https://v2.tauri.app/distribute/sign/linux/)).
- Testing the frontend on three engines, because Tauri uses the system web
  view: WebView2 on Windows, WKWebView on macOS, and WebKitGTK on Linux
  ([web view versions](https://v2.tauri.app/reference/webview-versions/)).
- A content security policy that allows the loopback API in `connect-src`
  ([CSP](https://v2.tauri.app/security/csp/)).

A minimal Tauri app can be under 600 KB ([Tauri](https://v2.tauri.app/start/)),
but the bundled Python runtime and its packages would dominate the size. That
is an inference from the sidecar design, not a measured figure.

## Consequences

- One command installs and one command opens ORKESTRAI, with a single process
  on loopback. The development setup is unchanged.
- In launcher mode, API URLs gain an `/api` prefix.
- Backups are plain zip files, not encrypted. Users must keep them private and
  copy them off the machine themselves; there are no scheduled backups.
- Restores rely on `flock` and are refused on Windows.
- A restore of an older backup is migrated on the next start. A backup from a
  newer version is refused.
- Packaging with Tauri stays open. It needs a Rust toolchain, a frozen Python
  sidecar, signing certificates (Apple's has a yearly fee), and testing on three
  web views. Those costs and accounts need explicit authorization before any
  work starts.
