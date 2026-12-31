# Install and run ORKESTRAI

This guide covers using ORKESTRAI day to day: install it once, open it with
one command, and back up your data. To work on ORKESTRAI's code, use the
development setup in the [README](../README.md) instead.

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.12. If uv finds no Python 3.12, `uv python install 3.12` installs one for uv.
- [Node.js](https://nodejs.org/en/download) 22.22, 24.15, or 26 and newer, with npm.
- Optional, for video rendering only: FFmpeg and FFprobe on the `PATH`. See [Render a reel](../README.md#render-a-reel).

## Install

From the repository root:

```sh
bash scripts/install.sh
```

The script checks the requirements first and stops with a message when one is
missing. Then it:

1. installs the backend packages into `backend/.venv` (`uv sync --locked`),
2. installs the frontend packages and builds the frontend into `frontend/dist`,
3. installs the video studio packages in `remotion-studio/`.

Nothing is installed globally. The first install downloads packages from PyPI
and the npm registry.

## Open ORKESTRAI

```sh
cd backend
uv run --locked python -m app.launcher
```

The launcher starts one server at `http://127.0.0.1:8000/` and opens it in
your browser. The API is under `http://127.0.0.1:8000/api/`, for example
`http://127.0.0.1:8000/api/health`. Press Ctrl+C to stop it.

Options:

| Option | Effect |
| --- | --- |
| `--port 8123` | Listen on another port. |
| `--host ::1` | Listen on another loopback address. Any address off loopback, such as `0.0.0.0`, is refused, because ORKESTRAI has no login. |
| `--no-browser` | Do not open the browser. |

If the launcher says the frontend build is missing, run `bash scripts/install.sh`
again.

## Back up your data

Your data lives in `backend/data/` (the database and copywriter results),
`backend/config/` (agents, teams, and workflows), and `clients/` (client
profiles and media). To back it all up, from `backend/`:

```sh
uv run --locked python -m app.backup create
```

This writes a dated zip file, such as
`backend/data/backups/orkestrai-20261231-101500.zip`. It is safe to run while
ORKESTRAI is open: the database is copied with SQLite's backup API, which gives
a consistent copy even during a run.

Rendered videos in `backend/data/productions/` are left out because they are
large and can be rendered again. Add `--include-productions` to keep them too.

To see your backups:

```sh
uv run --locked python -m app.backup list
```

Copy the zip files somewhere else, such as an external drive, to survive a disk
failure. Backups are not encrypted, so keep them as private as the data itself.

## Restore a backup

1. Stop ORKESTRAI. A restore refuses to run while a server is running.
2. See what the restore would replace:

   ```sh
   uv run --locked python -m app.backup restore orkestrai-20261231-101500.zip
   ```

   Without `--confirm`, nothing changes.
3. Restore:

   ```sh
   uv run --locked python -m app.backup restore orkestrai-20261231-101500.zip --confirm
   ```

Before replacing anything, the restore backs up the current state to a new
archive ending in `-before-restore.zip`. To undo a restore, restore that
archive. If a restore stops half way, for example on a
full disk, it prints the command that restores that archive.

A restore replaces the database and every folder the backup holds. Rendered
videos are replaced only when the backup includes them. A backup made by a
newer ORKESTRAI, with a database version this one does not know, is refused.
An older backup is upgraded the next time ORKESTRAI starts.

Restoring needs Linux or macOS, which let it check that no server is running.

## Update

```sh
git pull
bash scripts/install.sh
```

Back up first. Database changes apply automatically when ORKESTRAI starts.

## Desktop app

There is no desktop app yet. [ADR 0011](adr/0011-distribution.md) explains
what packaging ORKESTRAI with Tauri would take.
