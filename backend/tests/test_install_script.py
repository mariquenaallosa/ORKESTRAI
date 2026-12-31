import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "install.sh"
BASH = shutil.which("bash")

FAKE = """#!{bash}
printf '%s %s @ %s\\n' "${{0##*/}}" "$*" "$PWD" >> "{log}"
{body}
"""


@pytest.fixture
def tools(tmp_path):
    """A PATH holding only fake tools, which log their calls and do nothing."""
    folder = tmp_path / "bin"
    folder.mkdir()
    log = tmp_path / "calls.log"
    log.touch()

    def add(name, body=""):
        path = folder / name
        path.write_text(FAKE.format(bash=BASH, log=log, body=body))
        path.chmod(0o755)

    def calls():
        return log.read_text().splitlines()

    add("uv")
    add("node", "echo v24.15.0")
    add("npm")
    add("ffmpeg")
    add("ffprobe")
    return folder, add, calls


def install(folder, cwd=REPO, script=SCRIPT):
    return subprocess.run(
        [BASH, str(script)],
        cwd=cwd,
        env={"PATH": str(folder)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_install_syncs_the_backend_and_builds_the_frontend(tools):
    folder, _add, calls = tools

    result = install(folder)

    assert result.returncode == 0, result.stderr
    assert [call for call in calls() if not call.startswith("node ")] == [
        f"uv python find >=3.12,<3.13 @ {REPO}",
        f"uv sync --locked @ {REPO / 'backend'}",
        f"npm ci @ {REPO / 'frontend'}",
        f"npm run build @ {REPO / 'frontend'}",
        f"npm ci @ {REPO / 'remotion-studio'}",
    ]
    assert "uv run --locked python -m app.launcher" in result.stdout
    assert "FFmpeg" not in result.stdout


def test_install_works_from_the_scripts_folder(tools):
    folder, _add, calls = tools

    result = install(folder, cwd=REPO / "scripts", script="install.sh")

    assert result.returncode == 0, result.stderr
    assert f"uv sync --locked @ {REPO / 'backend'}" in calls()


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("uv", "uv is required and was not found."),
        ("node", "Node.js 22.22, 24.15, or 26 and newer is required"),
        ("npm", "npm is required and was not found."),
    ],
)
def test_a_missing_tool_stops_before_installing_anything(tools, missing, message):
    folder, _add, calls = tools
    (folder / missing).unlink()

    result = install(folder)

    assert result.returncode == 1
    assert message in result.stderr
    assert not any(" ci " in call or "sync" in call for call in calls())


def test_a_missing_python_stops_with_the_uv_command_to_install_it(tools):
    folder, add, calls = tools
    add("uv", 'if [ "$1" = python ]; then exit 2; fi')

    result = install(folder)

    assert result.returncode == 1
    assert "Python 3.12 is required" in result.stderr
    assert "uv python install 3.12" in result.stderr
    assert not any("sync" in call for call in calls())


@pytest.mark.parametrize(
    ("version", "supported"),
    [
        ("v20.11.0", False),
        ("v22.21.9", False),
        ("v22.22.0", True),
        ("v23.9.0", False),
        ("v24.14.1", False),
        ("v24.15.0", True),
        ("v25.0.0", False),
        ("v26.0.0", True),
        ("v30.1.2", True),
        ("garbage", False),
    ],
)
def test_node_versions_follow_the_package_engines(tools, version, supported):
    folder, add, _calls = tools
    add("node", f"echo {version}")

    result = install(folder)

    assert (result.returncode == 0) is supported
    if not supported:
        assert f"Node.js {version} is not supported" in result.stderr


def test_missing_ffmpeg_is_only_a_note(tools):
    folder, _add, _calls = tools
    (folder / "ffprobe").unlink()

    result = install(folder)

    assert result.returncode == 0
    assert "FFmpeg and FFprobe were not found" in result.stdout


def test_a_failing_step_stops_the_install(tools):
    folder, add, calls = tools
    add("npm", 'if [ "$1" = ci ]; then exit 7; fi')

    result = install(folder)

    assert result.returncode == 7
    assert not any("remotion-studio" in call for call in calls())
