"""Back up and restore ORKESTRAI's local data.

Usage, from backend/:
    uv run --locked python -m app.backup create [--include-productions]
    uv run --locked python -m app.backup list
    uv run --locked python -m app.backup restore ARCHIVE [--confirm]

An archive is a zip file with a manifest, a consistent copy of the database,
and the folders that hold the rest of the data. A restore first backs up the
current state, so it can always be undone.
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from alembic.script import ScriptDirectory

from app import catalog, clients, server_lock, teams, tools, workflow_defs
from app import main as api
from app.database import ALEMBIC_DIR

FORMAT = 1
MANIFEST = "manifest.json"
DATABASE_ENTRY = "data/orkestrai.db"
PRODUCTIONS = "data/productions"
PREFIX = "orkestrai-"


class BackupError(Exception):
    """A backup or restore that cannot go ahead, with a message for the user."""


def data_dir() -> Path:
    return api.DATABASE_PATH.parent


def backups_dir() -> Path:
    return data_dir() / "backups"


def sections(include_productions: bool) -> dict[str, Path]:
    """The folders an archive holds, by their path inside the archive."""
    folders = {
        "data/runs": api.RUNS_DIR,
        "config/agents": catalog.PROFILES_DIR,
        "config/teams": teams.TEAMS_DIR,
        "config/workflows": workflow_defs.WORKFLOWS_DIR,
        "clients": clients.CLIENTS_DIR,
    }
    if include_productions:
        # Rendered videos are large and can be rendered again, so they are
        # left out unless asked for.
        folders[PRODUCTIONS] = tools.PRODUCTIONS_DIR
    return folders


@contextmanager
def exclusive_lock() -> Iterator[None]:
    """Hold the server lock alone, or fail when a server is running."""
    try:
        with server_lock.exclusive(data_dir()):
            yield
    except server_lock.ServerRunning:
        raise BackupError(
            "ORKESTRAI is running. Stop the server before restoring a backup."
        ) from None
    except server_lock.LockUnsupported:
        raise BackupError("Restoring is only supported on Linux and macOS.") from None


def database_revision(path: Path) -> str | None:
    connection = sqlite3.connect(path)
    try:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.DatabaseError:
        return None
    finally:
        connection.close()
    return row[0] if row else None


def copy_database(source: Path, target: Path) -> None:
    """Copy a database with SQLite's backup API, which is consistent even while
    a server writes to it, and writes through the target's own journal."""
    reader = sqlite3.connect(source)
    writer = sqlite3.connect(target)
    try:
        reader.backup(writer)
    finally:
        writer.close()
        reader.close()


def folder_files(folder: Path) -> Iterator[Path]:
    """Every regular file under a folder, without following symbolic links."""
    for root, directories, names in os.walk(folder):
        directories.sort()
        for name in sorted(names):
            path = Path(root) / name
            if path.is_file() and not path.is_symlink():
                yield path


def new_archive_path(label: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    name = f"{PREFIX}{stamp}{f'-{label}' if label else ''}"
    path = backups_dir() / f"{name}.zip"
    number = 2
    while path.exists():
        path = backups_dir() / f"{name}-{number}.zip"
        number += 1
    return path


def create(include_productions: bool = False, label: str = "") -> Path:
    """Write a new archive of the current data and return its path."""
    backups_dir().mkdir(parents=True, exist_ok=True)
    target = new_archive_path(label)
    included = sections(include_productions)
    with tempfile.TemporaryDirectory(dir=backups_dir()) as scratch:
        partial = Path(scratch) / target.name
        copy = Path(scratch) / "orkestrai.db"
        has_database = api.DATABASE_PATH.is_file()
        if has_database:
            copy_database(api.DATABASE_PATH, copy)
        manifest = {
            "format": FORMAT,
            "created_at": datetime.now(UTC).isoformat(),
            "revision": database_revision(copy) if has_database else None,
            "database": has_database,
            "sections": list(included),
        }
        with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, json.dumps(manifest, indent=2))
            if has_database:
                archive.write(copy, DATABASE_ENTRY)
            for section, folder in included.items():
                for path in folder_files(folder):
                    relative = path.relative_to(folder).as_posix()
                    archive.write(path, f"{section}/{relative}")
        # Only a complete archive ever appears under its final name.
        os.replace(partial, target)
    return target


def list_backups() -> list[Path]:
    if not backups_dir().is_dir():
        return []
    # Oldest first. Two archives made in the same second differ only by a
    # suffix, so the file time orders them.
    return sorted(
        backups_dir().glob(f"{PREFIX}*.zip"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )


def known_revision(revision: str) -> bool:
    scripts = ScriptDirectory(str(ALEMBIC_DIR))
    return any(script.revision == revision for script in scripts.walk_revisions())


def entry_section(name: str, manifest_sections: list[str]) -> str | None:
    """The section an archive entry restores into, or None when it is unsafe."""
    # Check the raw parts: PurePosixPath would collapse "a//b" and hide an
    # absolute path after the section prefix.
    parts = name.split("/")
    if "\\" in name or any(part in ("", ".", "..") for part in parts):
        return None
    for section in manifest_sections:
        if name.startswith(section + "/") and name != section + "/":
            return section
    return None


def read_manifest(archive: zipfile.ZipFile) -> dict:
    """Check an archive before anything is restored from it."""
    try:
        manifest = json.loads(archive.read(MANIFEST))
    except KeyError:
        raise BackupError("the manifest is missing") from None
    except ValueError:
        raise BackupError("the manifest is not valid JSON") from None
    if not isinstance(manifest, dict):
        raise BackupError("the manifest is not valid")
    if manifest.get("format") != FORMAT:
        raise BackupError(f"unsupported format {manifest.get('format')}")
    known = sections(include_productions=True)
    listed = manifest.get("sections")
    if not isinstance(listed, list) or any(item not in known for item in listed):
        raise BackupError("the manifest lists unknown folders")
    revision = manifest.get("revision")
    if manifest.get("database"):
        if DATABASE_ENTRY not in archive.namelist():
            raise BackupError("the database is missing")
        if not isinstance(revision, str) or not known_revision(revision):
            raise BackupError(
                f"database revision {revision} is unknown; "
                "it was made by a newer ORKESTRAI"
            )
    for info in archive.infolist():
        name = info.filename
        if name == MANIFEST or (name == DATABASE_ENTRY and manifest.get("database")):
            continue
        if info.is_dir() or entry_section(name, listed) is None:
            raise BackupError(f"unexpected entry {name}")
    return manifest


def resolve_archive(value: str) -> Path:
    path = Path(value)
    if not path.is_file() and (backups_dir() / value).is_file():
        path = backups_dir() / value
    if not path.is_file():
        raise BackupError(f"No backup named {value} in {backups_dir()}.")
    return path


def replace_folder(target: Path, archive: zipfile.ZipFile, section: str) -> None:
    """Swap a folder for the archived copy, building the new one aside first."""
    target.parent.mkdir(parents=True, exist_ok=True)
    incoming = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    for info in archive.infolist():
        if not info.filename.startswith(section + "/"):
            continue
        destination = incoming / info.filename.removeprefix(section + "/")
        # read_manifest already refused unsafe names; never write outside anyway.
        if not destination.resolve().is_relative_to(incoming.resolve()):
            raise BackupError(f"unexpected entry {info.filename}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, destination.open("wb") as file:
            shutil.copyfileobj(source, file)
    outgoing = None
    if target.exists():
        outgoing = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
        outgoing.rmdir()
        target.rename(outgoing)
    incoming.rename(target)
    if outgoing is not None:
        # The previous contents are in the before-restore archive.
        shutil.rmtree(outgoing)


def restore(value: str, confirm: bool, out: IO[str]) -> int:
    path = resolve_archive(value)
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as error:
        raise BackupError(f"Not an ORKESTRAI backup: {path}: {error}.") from None
    with archive:
        try:
            manifest = read_manifest(archive)
        except BackupError as error:
            raise BackupError(f"Not an ORKESTRAI backup: {path}: {error}.") from None
        replaced = (["the database"] if manifest["database"] else []) + manifest[
            "sections"
        ]
        with exclusive_lock():
            if not confirm:
                print(
                    f"Restoring {path} would replace: {', '.join(replaced)}.\n"
                    "The current state is backed up first.\n"
                    "Run again with --confirm to restore.",
                    file=out,
                )
                return 1
            previous = create(
                include_productions=PRODUCTIONS in manifest["sections"],
                label="before-restore",
            )
            print(f"Saved the current state to {previous}.", file=out)
            try:
                if manifest["database"]:
                    with tempfile.TemporaryDirectory(dir=backups_dir()) as scratch:
                        copy = Path(archive.extract(DATABASE_ENTRY, scratch))
                        api.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
                        copy_database(copy, api.DATABASE_PATH)
                folders = sections(include_productions=True)
                for section in manifest["sections"]:
                    replace_folder(folders[section], archive, section)
            except (OSError, sqlite3.Error, BackupError) as error:
                raise BackupError(
                    f"The restore stopped half way: {error}\n"
                    "Some data may already be replaced. To go back to the state "
                    "before this restore, fix the cause and run:\n"
                    "  uv run --locked python -m app.backup restore "
                    f"{previous.name} --confirm"
                ) from None
    print(f"Restored {path}.", file=out)
    return 0


def size_text(size: int) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def main_command(arguments: argparse.Namespace) -> int:
    if arguments.command == "create":
        path = create(include_productions=arguments.include_productions)
        print(f"Backup written to {path} ({size_text(path.stat().st_size)}).")
        return 0
    if arguments.command == "list":
        found = list_backups()
        if not found:
            print(f"No backups yet in {backups_dir()}.")
        for path in found:
            print(f"{path.name}  {size_text(path.stat().st_size)}")
        return 0
    return restore(arguments.archive, arguments.confirm, sys.stdout)


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.backup",
        description="Back up and restore ORKESTRAI's local data.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    create_parser = commands.add_parser(
        "create",
        help="back up the database, config/, clients/ and copywriter runs",
    )
    create_parser.add_argument(
        "--include-productions",
        action="store_true",
        help="also back up rendered videos in data/productions",
    )
    commands.add_parser("list", help="list the backups in data/backups")
    restore_parser = commands.add_parser(
        "restore",
        help="replace the current data with a backup (the server must be stopped)",
    )
    restore_parser.add_argument(
        "archive", help="a backup file, or its name in data/backups"
    )
    restore_parser.add_argument(
        "--confirm",
        action="store_true",
        help="restore; without it, only show what would be replaced",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    try:
        return main_command(arguments)
    except BackupError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
