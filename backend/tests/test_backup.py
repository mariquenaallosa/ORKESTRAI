import asyncio
import json
import sqlite3
import zipfile
from uuid import uuid4

import pytest

from app import backup, catalog, clients, main, storage, tools, workflow_defs
from app.database import dispose_engines


@pytest.fixture(autouse=True)
def runs_dir(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("runs") / "runs"
    path.mkdir()
    monkeypatch.setattr(main, "RUNS_DIR", path)
    return path


def dump(path):
    connection = sqlite3.connect(path)
    try:
        return list(connection.iterdump())
    finally:
        connection.close()


def add_run(brief):
    storage.create_run(
        main.database(), run_id=uuid4(), workflow_id="copy-review", brief=brief
    )


def files(folder):
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def run(argv, capsys):
    code = backup.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def running_server():
    """Enter the API startup, as a running server would, and keep it open."""
    context = main.app.router.lifespan_context(main.app)
    loop = asyncio.new_event_loop()
    loop.run_until_complete(context.__aenter__())

    def stop():
        loop.run_until_complete(context.__aexit__(None, None, None))
        loop.close()

    return stop


def test_create_saves_the_database_config_clients_and_runs(
    database, runs_dir, workflows_dir, capsys
):
    add_run("first brief")
    (runs_dir / "copy.json").write_text("{}")
    workflows_dir.mkdir(parents=True, exist_ok=True)
    (workflows_dir / "flow.yaml").write_text("id: flow\n")

    code, out, _ = run(["create"], capsys)

    assert code == 0
    [archive] = backup.list_backups()
    assert archive.parent == database.parent / "backups"
    assert f"Backup written to {archive}" in out
    with zipfile.ZipFile(archive) as content:
        names = set(content.namelist())
        manifest = json.loads(content.read("manifest.json"))
    assert {
        "manifest.json",
        "data/orkestrai.db",
        "data/runs/copy.json",
        "config/workflows/flow.yaml",
        "config/agents/copywriter.yaml",
        "clients/aldisco/client.yaml",
    } <= names
    assert manifest["format"] == 1
    assert manifest["revision"] == "0008"
    assert manifest["sections"] == [
        "data/runs",
        "config/agents",
        "config/teams",
        "config/workflows",
        "clients",
    ]
    assert not any(name.startswith("data/productions/") for name in names)


def test_productions_are_included_only_when_asked(productions, capsys):
    (productions / "aldisco").mkdir()
    (productions / "aldisco" / "reel.mp4").write_bytes(b"video")

    assert run(["create"], capsys)[0] == 0
    assert run(["create", "--include-productions"], capsys)[0] == 0

    without, with_productions = backup.list_backups()
    with zipfile.ZipFile(without) as content:
        assert "data/productions/aldisco/reel.mp4" not in content.namelist()
    with zipfile.ZipFile(with_productions) as content:
        assert content.read("data/productions/aldisco/reel.mp4") == b"video"
        assert (
            "data/productions" in json.loads(content.read("manifest.json"))["sections"]
        )


def test_a_backup_taken_while_the_server_runs_restores_an_identical_database(
    database, capsys
):
    add_run("kept")
    stop = running_server()
    try:
        # A connection with an uncommitted write, as a run in progress has.
        writer = sqlite3.connect(database)
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE workflow_runs SET brief = 'uncommitted'")
        assert run(["create"], capsys)[0] == 0
        writer.rollback()
        writer.close()
        expected = dump(database)
        add_run("added after the backup")
    finally:
        stop()
    [archive] = backup.list_backups()

    code, out, _ = run(["restore", archive.name, "--confirm"], capsys)

    assert code == 0
    dispose_engines()
    assert dump(database) == expected
    assert f"Restored {archive}" in out


def test_restore_replaces_config_and_clients_and_keeps_the_previous_state(
    database, clients_dir, profiles_dir, runs_dir, capsys
):
    add_run("before")
    (runs_dir / "old.json").write_text("old")
    assert run(["create"], capsys)[0] == 0
    [archive] = backup.list_backups()
    expected = {
        "clients": files(clients_dir),
        "agents": files(profiles_dir),
        "runs": files(runs_dir),
        "database": dump(database),
    }
    # Change everything after the backup.
    add_run("after")
    (runs_dir / "old.json").unlink()
    (runs_dir / "new.json").write_text("new")
    (clients_dir / "aldisco" / "brand.md").write_text("changed brand")
    (clients_dir / "other").mkdir()
    (clients_dir / "other" / "client.yaml").write_text("id: other\n")
    (profiles_dir / "copywriter.yaml").write_text("changed: true\n")
    changed = {
        "clients": files(clients_dir),
        "agents": files(profiles_dir),
        "runs": files(runs_dir),
        "database": dump(database),
    }

    code, out, _ = run(["restore", str(archive), "--confirm"], capsys)

    assert code == 0
    dispose_engines()
    assert {
        "clients": files(clients_dir),
        "agents": files(profiles_dir),
        "runs": files(runs_dir),
        "database": dump(database),
    } == expected
    # The state the restore replaced is saved first, and restores back.
    [previous] = [path for path in backup.list_backups() if path != archive]
    assert "before-restore" in previous.name
    assert f"Saved the current state to {previous}" in out
    assert run(["restore", str(previous), "--confirm"], capsys)[0] == 0
    dispose_engines()
    assert {
        "clients": files(clients_dir),
        "agents": files(profiles_dir),
        "runs": files(runs_dir),
        "database": dump(database),
    } == changed


def test_restore_without_confirm_changes_nothing(database, clients_dir, capsys):
    add_run("before")
    assert run(["create"], capsys)[0] == 0
    [archive] = backup.list_backups()
    add_run("after")
    (clients_dir / "aldisco" / "brand.md").write_text("changed brand")
    before = (dump(database), files(clients_dir))

    code, out, _ = run(["restore", archive.name], capsys)

    assert code == 1
    assert "Run again with --confirm to restore." in out
    assert (dump(database), files(clients_dir)) == before
    assert backup.list_backups() == [archive]


def test_restore_refuses_while_the_server_runs(database, clients_dir, capsys):
    add_run("before")
    assert run(["create"], capsys)[0] == 0
    [archive] = backup.list_backups()
    add_run("after")
    stop = running_server()
    try:
        before = (dump(database), files(clients_dir))
        code, _, err = run(["restore", archive.name, "--confirm"], capsys)
    finally:
        stop()

    assert code == 1
    assert "ORKESTRAI is running. Stop the server before restoring a backup." in err
    assert (dump(database), files(clients_dir)) == before
    assert backup.list_backups() == [archive]


def test_the_server_can_start_again_after_its_lock_is_released(database, capsys):
    stop = running_server()
    stop()
    assert run(["create"], capsys)[0] == 0
    [archive] = backup.list_backups()

    assert run(["restore", archive.name, "--confirm"], capsys)[0] == 0


def write_archive(path, entries, manifest=None):
    with zipfile.ZipFile(path, "w") as content:
        if manifest is not None:
            content.writestr("manifest.json", json.dumps(manifest))
        for name, data in entries.items():
            content.writestr(name, data)


VALID = {"format": 1, "revision": "0007", "database": False, "sections": ["clients"]}


@pytest.mark.parametrize(
    ("entries", "manifest", "reason"),
    [
        ({}, None, "the manifest is missing"),
        ({}, {**VALID, "format": 99}, "unsupported format 99"),
        (
            {"data/orkestrai.db": "x"},
            {**VALID, "database": True, "revision": "9999"},
            "database revision 9999 is unknown",
        ),
        ({}, {**VALID, "database": True}, "the database is missing"),
        ({"../escape.txt": "x"}, VALID, "unexpected entry ../escape.txt"),
        ({"clients/../../escape.txt": "x"}, VALID, "unexpected entry"),
        ({"/etc/escape.txt": "x"}, VALID, "unexpected entry /etc/escape.txt"),
        ({"config/teams/a.yaml": "x"}, VALID, "unexpected entry config/teams/a.yaml"),
        ({"clients//tmp/escape.txt": "x"}, VALID, "unexpected entry clients//tmp"),
        ({"clients/./a.yaml": "x"}, VALID, "unexpected entry clients/./a.yaml"),
    ],
)
def test_an_invalid_archive_is_refused_without_changes(
    tmp_path, clients_dir, capsys, entries, manifest, reason
):
    archive = tmp_path / "bad.zip"
    write_archive(archive, entries, manifest)
    before = files(clients_dir)

    code, _, err = run(["restore", str(archive), "--confirm"], capsys)

    assert code == 1
    assert "Not an ORKESTRAI backup" in err
    assert reason in err
    assert files(clients_dir) == before
    assert not (tmp_path / "escape.txt").exists()
    assert backup.list_backups() == []


def test_a_file_that_is_not_a_zip_is_refused(tmp_path, capsys):
    archive = tmp_path / "notes.zip"
    archive.write_text("hello")

    code, _, err = run(["restore", str(archive), "--confirm"], capsys)

    assert code == 1
    assert "Not an ORKESTRAI backup" in err


def test_a_missing_archive_is_reported(capsys):
    code, _, err = run(["restore", "nope.zip", "--confirm"], capsys)

    assert code == 1
    assert "No backup named nope.zip" in err


def test_list_shows_the_backups(capsys):
    code, out, _ = run(["list"], capsys)
    assert code == 0
    assert "No backups yet" in out

    run(["create"], capsys)
    [archive] = backup.list_backups()
    code, out, _ = run(["list"], capsys)

    assert code == 0
    assert archive.name in out


def test_symbolic_links_are_not_followed(tmp_path, clients_dir, capsys):
    secret = tmp_path / "secret.txt"
    secret.write_text("outside")
    (clients_dir / "aldisco" / "link.txt").symlink_to(secret)

    assert run(["create"], capsys)[0] == 0

    [archive] = backup.list_backups()
    with zipfile.ZipFile(archive) as content:
        assert "clients/aldisco/link.txt" not in content.namelist()


def test_sections_point_at_the_live_folders():
    assert backup.sections(include_productions=True) == {
        "data/runs": main.RUNS_DIR,
        "config/agents": catalog.PROFILES_DIR,
        "config/teams": backup.teams.TEAMS_DIR,
        "config/workflows": workflow_defs.WORKFLOWS_DIR,
        "clients": clients.CLIENTS_DIR,
        "data/productions": tools.PRODUCTIONS_DIR,
    }


def test_a_double_slash_entry_never_writes_outside_the_folders(tmp_path, capsys):
    target = tmp_path / "outside" / "escape.txt"
    archive = tmp_path / "forged.zip"
    write_archive(archive, {f"clients/{target}": "x"}, VALID)

    code, _, err = run(["restore", str(archive), "--confirm"], capsys)

    assert code == 1
    assert "unexpected entry" in err
    assert not target.exists()


def test_a_restore_that_fails_half_way_names_the_archive_to_undo_it(
    clients_dir, monkeypatch, capsys
):
    assert run(["create"], capsys)[0] == 0
    [archive] = backup.list_backups()

    def broken(*_args):
        raise PermissionError("Permission denied: 'clients'")

    monkeypatch.setattr(backup, "replace_folder", broken)

    code, _, err = run(["restore", archive.name, "--confirm"], capsys)

    assert code == 1
    [previous] = [path for path in backup.list_backups() if path != archive]
    assert "The restore stopped half way: Permission denied" in err
    assert f"restore {previous.name} --confirm" in err
