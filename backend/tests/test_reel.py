import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main, render, storage, tools
from app.profiles import AgentProfile
from app.render import ReelBrief, RenderCancelled, RenderError, RenderProgress
from app.tools import TOOLS, ToolDenied, ToolFailed, invoke_tool
from tests.conftest import saved_events, saved_run

REELS = "/workflows/create-reel/runs"
FAKE_RENDER = Path(__file__).with_name("fake_render.py")

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="FFmpeg and FFprobe are required",
)


def make_video(path: Path, size: str, seconds: int) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi",
            "-i", f"color=c=black:s={size}:r=30:d={seconds}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


@pytest.fixture(scope="session")
def reel_video(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("media") / "reel.mp4", "1080x1920", 15)


@pytest.fixture
def fake_renderer(reel_video, monkeypatch):
    monkeypatch.setattr(render, "RENDER_COMMAND", (sys.executable, str(FAKE_RENDER)))
    monkeypatch.setenv("FAKE_REEL_SOURCE", str(reel_video))
    monkeypatch.setattr(render, "RENDER_STOP_GRACE_SECONDS", 1)


def client():
    return AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test")


async def wait_until(condition, timeout=10):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        assert loop.time() < deadline, "condition not met in time"
        await asyncio.sleep(0.05)


# --- Render adapter ----------------------------------------------------------


def run_render(title, output, *, cancellation=None, timeout=10):
    progress: list[RenderProgress] = []

    async def go():
        await render.render_reel(
            ReelBrief(title=title, subtitle="Sub"),
            output,
            on_progress=progress.append,
            cancellation=cancellation,
            timeout=timeout,
        )

    asyncio.run(go())
    return progress


def test_render_reports_real_progress_and_writes_the_video(
    fake_renderer, tmp_path, monkeypatch
):
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    output = tmp_path / "out" / "reel.mp4"
    output.parent.mkdir()

    progress = run_render("  Aldisco  ", output)

    assert [p.progress for p in progress] == [0, 0.5, 1]
    assert progress[-1].rendered_frames == 450
    assert output.stat().st_size > 0
    assert json.loads(log.read_text()) == {
        "composition": "AldiscoReel",
        "output": str(output),
        "props": {"title": "Aldisco", "subtitle": "Sub"},
    }


def test_render_passes_text_as_data_never_to_a_shell(fake_renderer, tmp_path):
    # A shell would run these commands in the adapter's working directory.
    marker = render.STUDIO_DIR / "pwned"
    output = tmp_path / "reel.mp4"

    run_render("$(touch pwned); touch pwned", output)

    assert output.exists()
    assert not marker.exists()


def test_render_ignores_lines_outside_the_protocol(fake_renderer, tmp_path):
    progress = run_render("noisy", tmp_path / "reel.mp4")
    assert [p.progress for p in progress] == [0, 0.5, 1]


@pytest.mark.parametrize(
    ("title", "reason", "message"),
    [
        ("fail", "failed", "Boom"),
        ("crash", "failed", None),
        ("no-file", "failed", None),
    ],
)
def test_render_failures_raise_render_error(
    fake_renderer, tmp_path, title, reason, message
):
    with pytest.raises(RenderError) as error:
        run_render(title, tmp_path / "reel.mp4")
    assert error.value.reason == reason
    assert error.value.message == message


def test_render_reports_a_missing_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "RENDER_COMMAND", (str(tmp_path / "no-node"),))
    with pytest.raises(RenderError) as error:
        run_render("Aldisco", tmp_path / "reel.mp4")
    assert error.value.reason == "unavailable"


@pytest.mark.parametrize("title", ["slow", "stubborn"])
def test_render_timeout_stops_the_process(fake_renderer, tmp_path, title):
    with pytest.raises(RenderError) as error:
        run_render(title, tmp_path / "reel.mp4", timeout=1)
    assert error.value.reason == "timeout"
    assert not (tmp_path / "reel.mp4").exists()


def test_render_kills_children_left_behind_by_the_adapter(fake_renderer, tmp_path):
    loop_time = []

    async def go():
        loop = asyncio.get_running_loop()
        start = loop.time()
        with pytest.raises(RenderError):
            await render.render_reel(
                ReelBrief(title="orphan", subtitle=""),
                tmp_path / "reel.mp4",
                on_progress=lambda _: None,
                timeout=10,
            )
        loop_time.append(loop.time() - start)

    asyncio.run(go())
    # Without the group kill, the child keeps stdout open until the timeout.
    assert loop_time[0] < 5


def test_render_cancellation_stops_the_process(fake_renderer, tmp_path):
    async def go():
        cancellation = asyncio.Event()
        progress: list[RenderProgress] = []

        async def cancel_after_progress():
            await wait_until(lambda: progress)
            cancellation.set()

        canceller = asyncio.create_task(cancel_after_progress())
        with pytest.raises(RenderCancelled):
            await render.render_reel(
                ReelBrief(title="slow", subtitle=""),
                tmp_path / "reel.mp4",
                on_progress=progress.append,
                cancellation=cancellation,
                timeout=10,
            )
        await canceller

    asyncio.run(go())
    assert not (tmp_path / "reel.mp4").exists()


# --- Media tools -------------------------------------------------------------

MEDIA_PROFILE = AgentProfile(
    id="media",
    name="Media",
    role="Checks media.",
    tools=("probe_media", "make_thumbnail"),
    permissions={"read_media": True, "write_media": True},
)


@pytest.fixture
def run_dir(productions, reel_video):
    directory = productions / "run"
    directory.mkdir()
    shutil.copyfile(reel_video, directory / "reel.mp4")
    return directory


def test_probe_media_reads_the_video_format(run_dir):
    output = asyncio.run(
        invoke_tool(
            MEDIA_PROFILE,
            "probe_media",
            {"directory": str(run_dir), "file": "reel.mp4"},
        )
    )
    assert output.model_dump() == {
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "duration_seconds": 15.0,
        "codec": "h264",
    }


@pytest.mark.parametrize(
    "file", ["../reel.mp4", "reel.mov", "/etc/passwd", "missing.mp4"]
)
def test_probe_media_only_reads_known_files_in_the_directory(run_dir, file):
    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                MEDIA_PROFILE,
                "probe_media",
                {"directory": str(run_dir), "file": file},
            )
        )


@pytest.mark.parametrize("where", ["outside", "root", "dotdot"])
def test_media_tools_only_use_production_directories(run_dir, reel_video, where):
    directory = {
        "outside": str(reel_video.parent),
        "root": str(run_dir.parent),
        "dotdot": f"{run_dir}/../../{reel_video.parent.name}",
    }[where]
    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                MEDIA_PROFILE,
                "probe_media",
                {"directory": directory, "file": "reel.mp4"},
            )
        )


def test_make_thumbnail_never_overwrites_a_file(run_dir):
    tmp_path = run_dir
    payload = {
        "directory": str(run_dir),
        "video": "reel.mp4",
        "thumbnail": "thumbnail.jpg",
    }
    output = asyncio.run(invoke_tool(MEDIA_PROFILE, "make_thumbnail", payload))
    assert output.model_dump() == {"file": "thumbnail.jpg"}
    original = (tmp_path / "thumbnail.jpg").read_bytes()
    assert original[:2] == b"\xff\xd8"

    with pytest.raises(ToolFailed):
        asyncio.run(invoke_tool(MEDIA_PROFILE, "make_thumbnail", payload))
    assert (tmp_path / "thumbnail.jpg").read_bytes() == original


def test_make_thumbnail_refuses_a_symlink(run_dir, tmp_path):
    target = tmp_path / "outside.jpg"
    (run_dir / "thumbnail.jpg").symlink_to(target)
    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                MEDIA_PROFILE,
                "make_thumbnail",
                {"directory": str(run_dir), "video": "reel.mp4",
                 "thumbnail": "thumbnail.jpg"},
            )
        )  # fmt: skip
    assert not target.exists()


def test_media_tools_require_their_permissions(reel_video):
    profile = MEDIA_PROFILE.model_copy(update={"permissions": {"read_media": True}})
    with pytest.raises(ToolDenied) as denial:
        asyncio.run(
            invoke_tool(
                profile,
                "make_thumbnail",
                {"directory": str(reel_video.parent), "video": "reel.mp4",
                 "thumbnail": "t.jpg"},
            )
        )  # fmt: skip
    assert denial.value.reason == "missing_permission"


def test_remotion_render_runs_only_through_its_adapter():
    profile = AgentProfile(
        id="r", name="R", role="R", tools=("remotion_render",),
        permissions={"render_video": True},
    )  # fmt: skip
    with pytest.raises(ToolFailed):
        asyncio.run(invoke_tool(profile, "remotion_render", {"title": "A"}))


def test_tools_endpoint_lists_media_tools():
    async def go():
        async with client() as http:
            return (await http.get("/tools")).json()

    tools = {tool["id"]: tool for tool in asyncio.run(go())}
    assert set(tools) == {
        "text_stats",
        "remotion_render",
        "probe_media",
        "make_thumbnail",
    }
    assert tools["remotion_render"]["permissions"] == ["render_video"]
    assert tools["make_thumbnail"]["permissions"] == ["read_media", "write_media"]
    assert set(TOOLS) == set(tools)


# --- create-reel workflow ----------------------------------------------------


async def start_reel(http, title="Aldisco Summer Session", subtitle="Vinyl culture"):
    return await http.post(
        f"{REELS}/background", json={"title": title, "subtitle": subtitle}
    )


def test_create_reel_renders_verifies_and_serves_the_files(fake_renderer, productions):
    async def go():
        async with client() as http:
            accepted = await start_reel(http)
            assert accepted.status_code == 202
            run_id = accepted.json()["run_id"]
            detail = await http.get(f"{REELS}/{run_id}")
            events = await http.get(f"{REELS}/{run_id}/events")
            video = await http.get(f"{REELS}/{run_id}/files/reel.mp4")
            thumbnail = await http.get(f"{REELS}/{run_id}/files/thumbnail.jpg")
            unknown = await http.get(f"{REELS}/{run_id}/files/brief.json")
            traversal = await http.get(f"{REELS}/{run_id}/files/..%2Freel.mp4")
            listed = await http.get(REELS)
            return run_id, detail, events, video, thumbnail, unknown, traversal, listed

    run_id, detail, events, video, thumbnail, unknown, traversal, listed = asyncio.run(
        go()
    )
    assert detail.status_code == 200
    run = detail.json()
    assert run["status"] == "completed"
    assert run["provider"] == "remotion"
    render_step, verify_step = run["steps"]
    assert render_step == {
        "agent": "render",
        "status": "completed",
        "output": "reel.mp4",
        "skills": ["aldisco-reel"],
        "tools": [
            {"tool": "remotion_render", "status": "completed",
             "output": {"file": "reel.mp4"}, "reason": None},
        ],
    }  # fmt: skip
    assert verify_step["status"] == "completed"
    assert verify_step["output"] == "1080×1920, 30 fps, 15.0 s, h264"
    assert verify_step["tools"] == [
        {"tool": "probe_media", "status": "completed", "reason": None,
         "output": {"width": 1080, "height": 1920, "fps": 30.0,
                    "duration_seconds": 15.0, "codec": "h264"}},
        {"tool": "make_thumbnail", "status": "completed", "reason": None,
         "output": {"file": "thumbnail.jpg"}},
    ]  # fmt: skip

    statuses = [(e["step"], e["status"], e.get("progress")) for e in events.json()]
    assert statuses == [
        ("render", "started", None),
        ("render", "progress", 0.0),
        ("render", "progress", 0.5),
        ("render", "progress", 1.0),
        ("render", "tool_completed", None),
        ("render", "completed", None),
        ("verify", "started", None),
        ("verify", "tool_completed", None),
        ("verify", "tool_completed", None),
        ("verify", "completed", None),
    ]
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"
    assert video.content == (productions / run_id / "reel.mp4").read_bytes()
    assert thumbnail.headers["content-type"] == "image/jpeg"
    assert unknown.status_code == 404
    assert traversal.status_code == 404
    assert listed.json() == [
        {"run_id": run_id, "status": "completed", "provider": "remotion"}
    ]
    assert json.loads(saved_run(UUID(run_id)).brief) == {
        "title": "Aldisco Summer Session",
        "subtitle": "Vinyl culture",
    }


def test_render_failure_fails_the_step_and_skips_verification(fake_renderer):
    async def go():
        async with client() as http:
            run_id = (await start_reel(http, title="fail")).json()["run_id"]
            return run_id, (await http.get(f"{REELS}/{run_id}")).json()

    run_id, run = asyncio.run(go())
    assert run["status"] == "failed"
    assert [(s["agent"], s["status"]) for s in run["steps"]] == [
        ("render", "failed"),
        ("verify", "skipped"),
    ]
    assert run["steps"][0]["tools"] == [
        {"tool": "remotion_render", "status": "failed", "output": None, "reason": None}
    ]
    events = saved_events(UUID(run_id))
    assert events[-3]["status"] == "tool_failed"
    assert events[-2] == {**events[-2], "step": "render", "status": "failed",
                          "reason": "render_error"}  # fmt: skip


def test_verification_fails_when_the_format_is_wrong(
    fake_renderer, tmp_path, monkeypatch
):
    small = make_video(tmp_path / "small.mp4", "320x240", 1)
    monkeypatch.setenv("FAKE_REEL_SOURCE", str(small))

    async def go():
        async with client() as http:
            run_id = (await start_reel(http)).json()["run_id"]
            return (await http.get(f"{REELS}/{run_id}")).json()

    run = asyncio.run(go())
    assert run["status"] == "failed"
    verify = run["steps"][1]
    assert verify["status"] == "failed"
    assert verify["tools"][0]["output"]["width"] == 320


def test_missing_render_permission_denies_the_tool(fake_renderer, monkeypatch):
    catalog = main.get_catalog()
    profile = catalog.profiles["video-producer"]
    monkeypatch.setitem(
        catalog.profiles,
        "video-producer",
        profile.model_copy(update={"permissions": {"read_media": True}}),
    )

    async def go():
        async with client() as http:
            run_id = (await start_reel(http)).json()["run_id"]
            return run_id, (await http.get(f"{REELS}/{run_id}")).json()

    run_id, run = asyncio.run(go())
    assert run["status"] == "failed"
    assert run["steps"][0]["tools"] == [
        {"tool": "remotion_render", "status": "denied", "output": None,
         "reason": "missing_permission"}
    ]  # fmt: skip
    assert {"step": "render", "status": "tool_denied", "tool": "remotion_render",
            "reason": "missing_permission"}.items() <= saved_events(
        UUID(run_id))[1].items()  # fmt: skip


def test_cancel_stops_the_render_and_a_second_render_waits(fake_renderer, monkeypatch):
    run_id = uuid4()
    monkeypatch.setattr(main, "uuid4", lambda: run_id)

    async def go():
        async with client() as http:
            first = asyncio.create_task(start_reel(http, title="slow"))
            await wait_until(
                lambda: any(e["status"] == "progress" for e in storage_events(run_id))
            )
            busy = await start_reel(http)
            # A file being written is not served while the run is running.
            (tools.PRODUCTIONS_DIR / str(run_id) / "reel.mp4").write_bytes(b"partial")
            partial = await http.get(f"{REELS}/{run_id}/files/reel.mp4")
            (tools.PRODUCTIONS_DIR / str(run_id) / "reel.mp4").unlink()
            cancel = await http.post(f"{REELS}/{run_id}/cancel")
            accepted = await first
            detail = await http.get(f"{REELS}/{run_id}")
            again = await http.post(f"{REELS}/{run_id}/cancel")
            return busy, partial, cancel, accepted, detail, again

    busy, partial, cancel, accepted, detail, again = asyncio.run(go())
    assert partial.status_code == 404
    assert busy.status_code == 409
    assert busy.json() == {"detail": "A render is already running."}
    assert cancel.status_code == 202
    assert accepted.status_code == 202
    run = detail.json()
    assert run["status"] == "cancelled"
    assert [(s["agent"], s["status"]) for s in run["steps"]] == [
        ("render", "cancelled"),
        ("verify", "skipped"),
    ]
    assert saved_events(run_id)[-1]["step"] == "workflow"
    assert again.status_code == 200
    assert not (tools.PRODUCTIONS_DIR / str(run_id) / "reel.mp4").exists()


def storage_events(run_id):
    return [e.model_dump() for _, e in storage.events_after(main.database(), run_id)]


def test_reel_input_is_validated():
    async def go():
        async with client() as http:
            blank = await start_reel(http, title="   ")
            long = await start_reel(http, title="x" * 61)
            extra = await http.post(
                f"{REELS}/background", json={"title": "A", "logo": "x.png"}
            )
            return blank, long, extra

    blank, long, extra = asyncio.run(go())
    assert blank.status_code == 422
    assert long.status_code == 422
    assert extra.status_code == 422


def test_workflows_do_not_share_runs(fake_renderer, monkeypatch):
    monkeypatch.delenv("ORKESTRAI_PROVIDER", raising=False)

    async def go():
        async with client() as http:
            reel_id = (await start_reel(http)).json()["run_id"]
            copy = await http.post(
                "/workflows/copy-review/runs", json={"brief": "Short brief"}
            )
            copy_id = copy.json()["run_id"]
            return (
                reel_id,
                copy_id,
                await http.get("/workflows/copy-review/runs"),
                await http.get(f"/workflows/copy-review/runs/{reel_id}"),
                await http.get(f"/workflows/copy-review/runs/{reel_id}/events"),
                await http.get(f"{REELS}/{copy_id}"),
                await http.get(f"{REELS}/{copy_id}/events"),
                await http.get(f"{REELS}/{copy_id}/files/reel.mp4"),
            )

    _, copy_id, copy_list, *wrong = asyncio.run(go())
    assert [run["run_id"] for run in copy_list.json()] == [copy_id]
    assert [response.status_code for response in wrong] == [404] * 5


def test_progress_is_stored_with_the_event(fake_renderer):
    async def go():
        async with client() as http:
            return (await start_reel(http)).json()["run_id"]

    run_id = UUID(asyncio.run(go()))
    progress = [e["progress"] for e in saved_events(run_id) if "progress" in e]
    assert progress == [0.0, 0.5, 1.0]
    assert saved_run(run_id).workflow_id == "create-reel"
