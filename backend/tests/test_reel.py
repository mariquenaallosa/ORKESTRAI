import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import clients, main, render, storage, tools
from app.profiles import AgentProfile
from app.render import (
    ReelBrand,
    ReelBrief,
    RenderCancelled,
    RenderError,
    RenderProgress,
)
from app.tools import TOOLS, ToolDenied, ToolFailed, invoke_tool
from tests.conftest import saved_events, saved_run

REELS = "/workflows/create-reel/runs"
ALDISCO = "?client_id=aldisco"
FAKE_RENDER = Path(__file__).with_name("fake_render.py")

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="FFmpeg and FFprobe are required",
)


def make_video(path: Path, size: str, seconds: int, *, audio=False) -> Path:
    tone = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi",
            "-i", f"color=c=black:s={size}:r=30:d={seconds}",
            *(tone if audio else []),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            *(["-c:a", "aac", "-shortest"] if audio else []),
            str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


def make_tone(path: Path, seconds: int, volume: float = 0.05) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi",
            "-i", f"sine=frequency=440:duration={seconds}",
            "-af", f"volume={volume}", str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


def loudness(path: Path) -> float:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "ebur128",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = result.stderr.rsplit("Summary:", 1)[1]
    return float(summary.split("I:", 1)[1].split("LUFS", 1)[0])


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


def aldisco_brand():
    aldisco = clients.get_client("aldisco")
    return ReelBrand(slogan=aldisco.slogans[0], colors=aldisco.colors)


def run_render(title, output, *, cancellation=None, timeout=10):
    progress: list[RenderProgress] = []

    async def go():
        await render.render_reel(
            ReelBrief(client_id="aldisco", title=title, subtitle="Sub"),
            aldisco_brand(),
            output,
            on_progress=progress.append,
            cancellation=cancellation,
            timeout=timeout,
        )

    asyncio.run(go())
    return progress


ALDISCO_COLORS = {
    "background": "#10141D",
    "surface": "#1A2230",
    "primary": "#8798FF",
    "accent": "#61DAFB",
    "text": "#E8EDF5",
    "muted": "#94A3B8",
}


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
        "composition": "BrandReel",
        "output": str(output),
        "format": "9x16",
        "fps": 30,
        "durationSeconds": 15,
        "props": {
            "title": "Aldisco",
            "subtitle": "Sub",
            "slogan": "Lo viejo sí funciona.",
            "colors": ALDISCO_COLORS,
        },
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
                ReelBrief(client_id="aldisco", title="orphan", subtitle=""),
                aldisco_brand(),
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
                ReelBrief(client_id="aldisco", title="slow", subtitle=""),
                aldisco_brand(),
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
    directory = productions / "aldisco" / "run"
    directory.mkdir(parents=True)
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
        "audio_codec": None,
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


@pytest.mark.parametrize("where", ["outside", "root", "client", "nested", "dotdot"])
def test_media_tools_only_use_production_directories(run_dir, reel_video, where):
    nested = run_dir / "nested"
    nested.mkdir()
    shutil.copyfile(reel_video, nested / "reel.mp4")
    shutil.copyfile(reel_video, run_dir.parent / "reel.mp4")
    directory = {
        "outside": str(reel_video.parent),
        "root": str(run_dir.parent.parent),
        "client": str(run_dir.parent),
        "nested": str(nested),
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
        "normalize_audio",
    }
    assert tools["normalize_audio"]["permissions"] == ["read_media", "write_media"]
    assert tools["remotion_render"]["permissions"] == ["render_video"]
    assert tools["make_thumbnail"]["permissions"] == ["read_media", "write_media"]
    assert set(TOOLS) == set(tools)


# --- create-reel workflow ----------------------------------------------------


async def start_reel(
    http,
    title="Aldisco Summer Session",
    subtitle="Vinyl culture",
    client_id="aldisco",
):
    return await http.post(
        f"{REELS}/background",
        json={"client_id": client_id, "title": title, "subtitle": subtitle},
    )


def test_create_reel_renders_verifies_and_serves_the_files(fake_renderer, productions):
    async def go():
        async with client() as http:
            accepted = await start_reel(http)
            assert accepted.status_code == 202
            run_id = accepted.json()["run_id"]
            detail = await http.get(f"{REELS}/{run_id}")
            events = await http.get(f"{REELS}/{run_id}/events")
            files = f"{REELS}/{run_id}/files"
            video = await http.get(f"{files}/reel.mp4{ALDISCO}")
            thumbnail = await http.get(f"{files}/thumbnail.jpg{ALDISCO}")
            unknown = await http.get(f"{files}/brief.json{ALDISCO}")
            traversal = await http.get(f"{files}/..%2Freel.mp4{ALDISCO}")
            listed = await http.get(REELS + ALDISCO)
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
        "skills": ["brand-reel"],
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
                    "duration_seconds": 15.0, "codec": "h264",
                    "audio_codec": None}},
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
    assert video.content == (productions / "aldisco" / run_id / "reel.mp4").read_bytes()
    assert thumbnail.headers["content-type"] == "image/jpeg"
    assert unknown.status_code == 404
    assert traversal.status_code == 404
    assert listed.json() == [
        {
            "run_id": run_id,
            "status": "completed",
            "provider": "remotion",
            "title": "Aldisco Summer Session",
            "campaign": "",
            "formats": ["9x16"],
        }
    ]
    assert json.loads(saved_run(UUID(run_id)).brief) == {
        "client_id": "aldisco",
        "title": "Aldisco Summer Session",
        "subtitle": "Vinyl culture",
    }
    assert saved_run(UUID(run_id)).client_id == "aldisco"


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
            video = tools.PRODUCTIONS_DIR / "aldisco" / str(run_id) / "reel.mp4"
            video.write_bytes(b"partial")
            partial = await http.get(f"{REELS}/{run_id}/files/reel.mp4{ALDISCO}")
            video.unlink()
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
    assert not (tools.PRODUCTIONS_DIR / "aldisco" / str(run_id) / "reel.mp4").exists()


def storage_events(run_id):
    return [e.model_dump() for _, e in storage.events_after(main.database(), run_id)]


def test_reel_input_is_validated():
    async def go():
        async with client() as http:
            blank = await start_reel(http, title="   ")
            long = await start_reel(http, title="x" * 61)
            extra = await http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", "logo": "x.png"},
            )
            no_client = await http.post(f"{REELS}/background", json={"title": "A"})
            unsafe = await start_reel(http, client_id="../aldisco")
            unknown = await start_reel(http, client_id="nobody")
            return blank, long, extra, no_client, unsafe, unknown

    blank, long, extra, no_client, unsafe, unknown = asyncio.run(go())
    assert blank.status_code == 422
    assert long.status_code == 422
    assert extra.status_code == 422
    assert no_client.status_code == 422
    assert unsafe.status_code == 422
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Client not found."}


def test_templates_catalog_lists_templates_and_formats():
    async def go():
        async with client() as http:
            return (await http.get("/creative/templates")).json()

    data = asyncio.run(go())
    assert [t["id"] for t in data["templates"]] == [
        "BrandReel",
        "TitleCard",
        "LowerThird",
    ]
    assert data["formats"] == [
        {"id": "9x16", "width": 1080, "height": 1920},
        {"id": "4x5", "width": 1080, "height": 1350},
        {"id": "1x1", "width": 1080, "height": 1080},
        {"id": "16x9", "width": 1920, "height": 1080},
    ]
    assert data["frame_rates"] == [24, 25, 30]
    assert (data["min_duration_seconds"], data["max_duration_seconds"]) == (5, 60)


def test_render_request_follows_the_template(fake_renderer, tmp_path, monkeypatch):
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    brief = ReelBrief(
        client_id="aldisco",
        title="Entrevista",
        template="LowerThird",
        name=" Ana ",
        role="Host",
        fps=25,
        duration_seconds=6,
    )

    async def go():
        await render.render_reel(
            brief,
            aldisco_brand(),
            tmp_path / "lower.mp4",
            on_progress=lambda _: None,
            format_id="1x1",
        )

    asyncio.run(go())
    assert json.loads(log.read_text()) == {
        "composition": "LowerThird",
        "output": str(tmp_path / "lower.mp4"),
        "format": "1x1",
        "fps": 25,
        "durationSeconds": 6,
        "props": {"name": "Ana", "role": "Host", "colors": ALDISCO_COLORS},
    }
    card = ReelBrief(client_id="aldisco", title="T", template="TitleCard", text="X")
    assert render.template_props(card, aldisco_brand()) == {
        "title": "T",
        "text": "X",
        "colors": ALDISCO_COLORS,
    }


def test_template_brief_fields_are_validated():
    async def go():
        async with client() as http:
            post = lambda body: http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", **body},
            )
            return [
                await post({"template": "Other"}),
                await post({"template": "LowerThird"}),
                await post({"fps": 60}),
                await post({"duration_seconds": 4}),
                await post({"duration_seconds": 61}),
                await post({"text": "x" * 201}),
            ]

    responses = asyncio.run(go())
    assert [r.status_code for r in responses] == [422] * 6
    assert "A lower third needs a name." in responses[1].text


def test_verification_checks_the_requested_frame_rate_and_length(
    fake_renderer, tmp_path, monkeypatch
):
    short = make_video(tmp_path / "short.mp4", "1080x1920", 6)
    monkeypatch.setenv("FAKE_REEL_SOURCE", str(short))

    async def go():
        async with client() as http:
            ok = await http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", "duration_seconds": 6},
            )
            wrong_fps = await http.post(
                f"{REELS}/background",
                json={
                    "client_id": "aldisco",
                    "title": "A",
                    "duration_seconds": 6,
                    "fps": 25,
                },
            )
            ids = [ok.json()["run_id"], wrong_fps.json()["run_id"]]
            return [(await http.get(f"{REELS}/{i}")).json() for i in ids], ids

    (ok, wrong), ids = asyncio.run(go())
    assert ok["status"] == "completed"
    assert ok["steps"][1]["output"] == "1080×1920, 30 fps, 6.0 s, h264"
    assert json.loads(saved_run(UUID(ids[0])).brief) == {
        "client_id": "aldisco",
        "title": "A",
        "duration_seconds": 6,
    }
    assert wrong["status"] == "failed"
    assert wrong["steps"][1]["status"] == "failed"


def add_asset(clients_dir, client_id, kind, name, content=b"image"):
    folder = clients_dir / client_id / "assets" / kind
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(content)
    return folder / name


def test_logo_and_captions_reach_the_adapter_through_a_temporary_folder(
    fake_renderer, clients_dir, tmp_path, monkeypatch
):
    logo = add_asset(clients_dir, "aldisco", "logos", "Logo.png", b"original logo")
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    captions = [{"start": 0, "end": 2, "text": "Hola"}]

    async def go():
        async with client() as http:
            accepted = await http.post(
                f"{REELS}/background",
                json={
                    "client_id": "aldisco",
                    "title": "A",
                    "logo": "Logo.png",
                    "captions": captions,
                },
            )
            run_id = accepted.json()["run_id"]
            return run_id, (await http.get(f"{REELS}/{run_id}")).json()

    run_id, run = asyncio.run(go())
    assert run["status"] == "completed"
    request = json.loads(log.read_text())
    assert request["props"]["logo"] == "Logo.png"
    assert request["props"]["captions"] == [{"start": 0.0, "end": 2.0, "text": "Hola"}]
    public = Path(request["publicDir"])
    assert public.is_absolute()
    # The copy is removed after the render and the original is untouched.
    assert not public.exists()
    assert logo.read_bytes() == b"original logo"
    assert json.loads(saved_run(UUID(run_id)).brief)["logo"] == "Logo.png"


def test_a_render_without_logo_sends_no_public_folder(
    fake_renderer, tmp_path, monkeypatch
):
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))

    async def go():
        async with client() as http:
            await start_reel(http)

    asyncio.run(go())
    request = json.loads(log.read_text())
    assert "publicDir" not in request
    assert "logo" not in request["props"]
    assert "captions" not in request["props"]


def test_logo_and_captions_are_validated(fake_renderer, clients_dir):
    other = clients_dir / "other"
    other.mkdir()
    add_asset(clients_dir, "other", "logos", "theirs.png")
    add_asset(clients_dir, "aldisco", "logos", "real.png")
    (clients_dir / "aldisco" / "assets" / "logos" / "link.png").symlink_to(
        clients_dir / "other" / "assets" / "logos" / "theirs.png"
    )

    async def go():
        async with client() as http:
            post = lambda body: http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", **body},
            )
            caption = {"start": 0, "end": 1, "text": "Hi"}
            return [
                await post({"logo": "theirs.png"}),
                await post({"logo": "../other/assets/logos/theirs.png"}),
                await post({"logo": "link.png"}),
                await post({"logo": "real.gif"}),
                await post({"captions": [{**caption, "end": 16}]}),
                await post(
                    {"captions": [caption, {**caption, "start": 0.5, "end": 2}]}
                ),
                await post({"captions": [{**caption, "end": 0}]}),
                await post({"captions": [{**caption, "text": " "}]}),
            ]

    responses = asyncio.run(go())
    assert [r.status_code for r in responses] == [422] * 8
    assert responses[0].json() == {
        "detail": "Logo not found for this client: theirs.png."
    }
    assert responses[2].json() == {
        "detail": "Logo not found for this client: link.png."
    }
    assert "Caption 1 must end by 15 s." in responses[4].text
    assert "Caption 2 starts before caption 1 ends." in responses[5].text


RIGHTS = "Tengo los derechos de uso de este audio"


def test_normalize_audio_writes_a_new_file_at_minus_14_lufs(run_dir, clients_dir):
    source = make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)
    before = source.read_bytes()
    payload = {
        "client_id": "aldisco",
        "file": "song.wav",
        "directory": str(run_dir),
        "output": "music.wav",
        "duration_seconds": 6,
    }
    output = asyncio.run(invoke_tool(AUDIO_PROFILE, "normalize_audio", payload))
    assert output.model_dump() == {"file": "music.wav"}
    normalized = run_dir / "music.wav"
    assert abs(loudness(normalized) - -14) <= 1.5
    assert abs(loudness(source) - -14) > 5
    assert source.read_bytes() == before
    # Never overwrites, and only reads the client's own audio.
    with pytest.raises(ToolFailed):
        asyncio.run(invoke_tool(AUDIO_PROFILE, "normalize_audio", payload))
    for change in (
        {"file": "../song.wav"},
        {"file": "missing.wav"},
        {"client_id": "other"},
    ):
        with pytest.raises(ToolFailed):
            asyncio.run(
                invoke_tool(
                    AUDIO_PROFILE,
                    "normalize_audio",
                    {**payload, "output": "other.wav", **change},
                )
            )


def test_normalize_audio_only_writes_into_the_same_clients_run(
    run_dir, clients_dir, productions
):
    make_tone(clients_dir / "other" / "assets" / "audio" / "song.wav", 5)
    # A complete second client, so only the client/run mismatch can refuse it.
    shutil.copyfile(
        clients_dir / "aldisco" / "client.yaml", clients_dir / "other" / "client.yaml"
    )
    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                AUDIO_PROFILE,
                "normalize_audio",
                {
                    "client_id": "other",
                    "file": "song.wav",
                    "directory": str(run_dir),
                    "output": "music.wav",
                    "duration_seconds": 5,
                },
            )
        )
    assert not (run_dir / "music.wav").exists()


def test_reel_summary_tolerates_unexpected_stored_formats():
    from app.reel import reel_summary

    run_id = uuid4()
    for brief in (
        '{"title": "A", "formats": null}',
        '{"title": "A", "formats": "1x1"}',
    ):
        summary = reel_summary(run_id, "completed", "remotion", brief)
        assert summary.formats == ["9x16"]
    assert reel_summary(run_id, "failed", "remotion", "[]").title == ""


AUDIO_PROFILE = AgentProfile(
    id="audio",
    name="Audio",
    role="Normalizes audio.",
    tools=("normalize_audio",),
    permissions={"read_media": True, "write_media": True},
)


def test_music_requires_the_rights_confirmation(fake_renderer, clients_dir):
    make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)

    async def go():
        async with client() as http:
            post = lambda music: http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", "music": music},
            )
            return [
                await post({"file": "song.wav"}),
                await post({"file": "song.wav", "rights_confirmation": "yes"}),
                await post({"file": "missing.wav", "rights_confirmation": RIGHTS}),
                await post(
                    {"file": "song.wav", "rights_confirmation": RIGHTS, "volume": 2}
                ),
            ]

    responses = asyncio.run(go())
    assert [r.status_code for r in responses] == [422] * 4
    for response in responses[:2]:
        message = response.json()["detail"][0]["msg"]
        assert message == f'Value error, To use music, confirm: "{RIGHTS}".'
    assert responses[2].json() == {
        "detail": "Music not found for this client: missing.wav."
    }


def test_music_is_normalized_rendered_and_verified(
    fake_renderer, clients_dir, tmp_path, monkeypatch, productions
):
    source = make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)
    before = source.read_bytes()
    monkeypatch.setenv(
        "FAKE_REEL_SOURCE",
        str(make_video(tmp_path / "v.mp4", "1080x1920", 15, audio=True)),
    )
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    music = {
        "file": "song.wav",
        "volume": 0.5,
        "fade_seconds": 2,
        "rights_confirmation": RIGHTS,
    }

    async def go():
        async with client() as http:
            accepted = await http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", "music": music},
            )
            run_id = accepted.json()["run_id"]
            return run_id, (await http.get(f"{REELS}/{run_id}")).json()

    run_id, run = asyncio.run(go())
    assert run["status"] == "completed"
    render_step, verify_step = run["steps"]
    assert [t["tool"] for t in render_step["tools"]] == [
        "normalize_audio",
        "remotion_render",
    ]
    assert verify_step["tools"][0]["output"]["audio_codec"] == "aac"
    request = json.loads(log.read_text())
    assert request["props"]["music"] == {
        "file": "music.wav",
        "volume": 0.5,
        "fadeSeconds": 2.0,
    }
    assert (productions / "aldisco" / run_id / "music.wav").is_file()
    assert source.read_bytes() == before
    stored = json.loads(saved_run(UUID(run_id)).brief)
    assert stored["music"]["rights_confirmation"] == RIGHTS


def test_verification_fails_when_music_is_missing_from_the_video(
    fake_renderer, clients_dir
):
    make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)

    async def go():
        async with client() as http:
            accepted = await http.post(
                f"{REELS}/background",
                json={
                    "client_id": "aldisco",
                    "title": "A",
                    "music": {"file": "song.wav", "rights_confirmation": RIGHTS},
                },
            )
            return (await http.get(f"{REELS}/{accepted.json()['run_id']}")).json()

    run = asyncio.run(go())
    assert run["status"] == "failed"
    assert run["steps"][1]["status"] == "failed"


def test_one_run_renders_every_format_in_sequence(
    fake_renderer, tmp_path, monkeypatch, productions, clients_dir
):
    square = make_video(tmp_path / "square.mp4", "1080x1080", 15, audio=True)
    vertical = make_video(tmp_path / "vertical.mp4", "1080x1920", 15, audio=True)
    sources = {"9x16": vertical, "1x1": square}
    make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)
    requests: list[dict] = []
    original = render.render_request

    def spy(brief, brand, output, format_id, public_dir=None):
        request = original(brief, brand, output, format_id, public_dir)
        requests.append(request)
        monkeypatch.setenv("FAKE_REEL_SOURCE", str(sources[format_id]))
        return request

    monkeypatch.setattr(render, "render_request", spy)

    async def go():
        async with client() as http:
            accepted = await http.post(
                f"{REELS}/background",
                json={
                    "client_id": "aldisco",
                    "title": "Summer",
                    "campaign": " Verano 2027 ",
                    "formats": ["9x16", "1x1"],
                    "music": {"file": "song.wav", "rights_confirmation": RIGHTS},
                },
            )
            run_id = accepted.json()["run_id"]
            files = f"{REELS}/{run_id}/files"
            return (
                run_id,
                (await http.get(f"{REELS}/{run_id}")).json(),
                await http.get(f"{files}/reel-1x1.mp4{ALDISCO}"),
                await http.get(f"{files}/thumbnail-9x16.jpg{ALDISCO}"),
                await http.get(f"{files}/reel.mp4{ALDISCO}"),
                (await http.get(REELS + ALDISCO)).json(),
            )

    run_id, run, square_file, thumbnail, plain, listed = asyncio.run(go())
    assert run["status"] == "completed"
    assert [step["agent"] for step in run["steps"]] == [
        "render-9x16",
        "verify-9x16",
        "render-1x1",
        "verify-1x1",
    ]
    assert run["steps"][1]["output"] == "1080×1920, 30 fps, 15.0 s, h264"
    assert run["steps"][3]["output"] == "1080×1080, 30 fps, 15.0 s, h264"
    assert [r["format"] for r in requests] == ["9x16", "1x1"]
    assert [Path(r["output"]).name for r in requests] == [
        "reel-9x16.mp4",
        "reel-1x1.mp4",
    ]
    # The track is normalized once and used by every format.
    tools_used = [t["tool"] for step in run["steps"] for t in step["tools"]]
    assert tools_used.count("normalize_audio") == 1
    assert square_file.status_code == 200
    assert thumbnail.headers["content-type"] == "image/jpeg"
    assert plain.status_code == 404
    folder = productions / "aldisco" / run_id
    assert sorted(p.name for p in folder.iterdir()) == [
        "music.wav",
        "reel-1x1.mp4",
        "reel-9x16.mp4",
        "thumbnail-1x1.jpg",
        "thumbnail-9x16.jpg",
    ]
    assert listed[0]["campaign"] == "Verano 2027"
    assert listed[0]["formats"] == ["9x16", "1x1"]


def test_a_failed_format_does_not_stop_the_others(fake_renderer, tmp_path, monkeypatch):
    square = make_video(tmp_path / "square.mp4", "1080x1080", 15)
    original = render.render_request

    def spy(brief, brand, output, format_id, public_dir=None):
        # The vertical render gets a square video, so its verification fails.
        monkeypatch.setenv("FAKE_REEL_SOURCE", str(square))
        return original(brief, brand, output, format_id, public_dir)

    monkeypatch.setattr(render, "render_request", spy)

    async def go():
        async with client() as http:
            accepted = await http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", "formats": ["9x16", "1x1"]},
            )
            return (await http.get(f"{REELS}/{accepted.json()['run_id']}")).json()

    run = asyncio.run(go())
    assert run["status"] == "failed"
    assert [(s["agent"], s["status"]) for s in run["steps"]] == [
        ("render-9x16", "completed"),
        ("verify-9x16", "failed"),
        ("render-1x1", "completed"),
        ("verify-1x1", "completed"),
    ]


def test_formats_and_campaign_are_validated():
    async def go():
        async with client() as http:
            post = lambda body: http.post(
                f"{REELS}/background",
                json={"client_id": "aldisco", "title": "A", **body},
            )
            return [
                await post({"formats": []}),
                await post({"formats": ["9x16", "9x16"]}),
                await post({"formats": ["2x1"]}),
                await post({"campaign": "x" * 61}),
            ]

    responses = asyncio.run(go())
    assert [r.status_code for r in responses] == [422] * 4
    assert "Each format can be chosen once." in responses[1].text


def test_preview_returns_one_frame_as_png_without_rendering_video(
    fake_renderer, clients_dir, tmp_path, monkeypatch, productions
):
    add_asset(clients_dir, "aldisco", "logos", "Logo.png")
    make_tone(clients_dir / "aldisco" / "assets" / "audio" / "song.wav", 20)
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    brief = {
        "client_id": "aldisco",
        "title": "A",
        "formats": ["9x16", "1x1"],
        "fps": 25,
        "logo": "Logo.png",
        "music": {"file": "song.wav", "rights_confirmation": RIGHTS},
    }

    async def go():
        async with client() as http:
            return await http.post(
                "/creative/preview",
                json={"brief": brief, "format": "1x1", "seconds": 2},
            )

    response = asyncio.run(go())
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    request = json.loads(log.read_text())
    assert request["mode"] == "still"
    assert request["frame"] == 50
    assert request["format"] == "1x1"
    assert request["output"].endswith(".png")
    assert request["props"]["logo"] == "Logo.png"
    # Audio plays no part in a still, so the track is not normalized.
    assert "music" not in request["props"]
    assert not Path(request["output"]).exists()
    assert not Path(request["publicDir"]).exists()
    assert not any(productions.rglob("*"))


def test_preview_defaults_to_the_first_format_and_is_validated(
    fake_renderer, tmp_path, monkeypatch
):
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))
    brief = {"client_id": "aldisco", "title": "A", "formats": ["4x5"]}

    async def go():
        async with client() as http:
            post = lambda body: http.post("/creative/preview", json=body)
            return [
                await post({"brief": brief}),
                await post({"brief": brief, "seconds": 15}),
                await post({"brief": brief, "format": "1x1"}),
                await post({"brief": {**brief, "logo": "missing.png"}}),
                await post({"brief": {**brief, "client_id": "nobody"}}),
                await post({"brief": {**brief, "title": "fail"}}),
            ]

    ok, late, other_format, logo, client_missing, failed = asyncio.run(go())
    assert ok.status_code == 200
    request = json.loads(log.read_text())
    assert (request["format"], request["frame"]) == ("4x5", 90)
    assert late.status_code == 422
    assert "The preview time must be within the video." in late.text
    assert other_format.status_code == 422
    assert "Preview one of the brief's formats." in other_format.text
    assert logo.json() == {"detail": "Logo not found for this client: missing.png."}
    assert client_missing.status_code == 404
    assert failed.status_code == 502
    assert failed.json() == {"detail": "The preview could not be rendered."}


def test_preview_waits_for_no_running_render(fake_renderer, monkeypatch):
    monkeypatch.setattr(main, "_active_renders", {uuid4()})

    async def go():
        async with client() as http:
            return await http.post(
                "/creative/preview",
                json={"brief": {"client_id": "aldisco", "title": "A"}},
            )

    response = asyncio.run(go())
    assert response.status_code == 409
    assert response.json() == {"detail": "A render is already running."}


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
                await http.get(f"{REELS}/{copy_id}/files/reel.mp4{ALDISCO}"),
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


# --- Client isolation --------------------------------------------------------

SECOND_CLIENT = {
    "id": "test-label",
    "name": "Test Label",
    "colors": {
        "background": "#101010",
        "surface": "#202020",
        "primary": "#FF8800",
        "accent": "#00AA88",
        "text": "#FAFAFA",
        "muted": "#A0A0A0",
    },
    "slogans": ["Test slogan."],
}


def test_clients_produce_isolated_reels(
    fake_renderer, productions, tmp_path, monkeypatch
):
    log = tmp_path / "request.json"
    monkeypatch.setenv("FAKE_REQUEST_LOG", str(log))

    async def render_for(http, client_id):
        run_id = (await start_reel(http, client_id=client_id)).json()["run_id"]
        return run_id, json.loads(log.read_text())["props"]

    async def go():
        async with client() as http:
            assert (await http.post("/clients", json=SECOND_CLIENT)).status_code == 201
            aldisco_id, aldisco_props = await render_for(http, "aldisco")
            label_id, label_props = await render_for(http, "test-label")
            responses = {
                "aldisco_list": await http.get(REELS + ALDISCO),
                "label_list": await http.get(f"{REELS}?client_id=test-label"),
                "own": await http.get(f"{REELS}/{label_id}/files/reel.mp4"
                                      "?client_id=test-label"),
                "cross": await http.get(f"{REELS}/{aldisco_id}/files/reel.mp4"
                                        "?client_id=test-label"),
                "no_client": await http.get(f"{REELS}/{aldisco_id}/files/reel.mp4"),
                "unsafe_list": await http.get(f"{REELS}?client_id=..%2Faldisco"),
                "unscoped_list": await http.get(REELS),
            }  # fmt: skip
            return aldisco_id, aldisco_props, label_id, label_props, responses

    aldisco_id, aldisco_props, label_id, label_props, responses = asyncio.run(go())

    # Each run writes only inside its own client's folder.
    assert (productions / "aldisco" / aldisco_id / "reel.mp4").is_file()
    assert (productions / "test-label" / label_id / "reel.mp4").is_file()
    assert sorted(p.name for p in (productions / "aldisco").iterdir()) == [aldisco_id]
    assert sorted(p.name for p in (productions / "test-label").iterdir()) == [label_id]
    # The render receives only the active client's brand.
    assert aldisco_props["slogan"] == "Lo viejo sí funciona."
    assert aldisco_props["colors"] == ALDISCO_COLORS
    assert label_props["slogan"] == "Test slogan."
    assert label_props["colors"] == SECOND_CLIENT["colors"]
    # Listings and files are scoped to one client.
    assert [r["run_id"] for r in responses["aldisco_list"].json()] == [aldisco_id]
    assert [r["run_id"] for r in responses["label_list"].json()] == [label_id]
    assert responses["own"].status_code == 200
    assert responses["cross"].status_code == 404
    assert responses["no_client"].status_code == 422
    assert responses["unsafe_list"].status_code == 422
    assert responses["unscoped_list"].status_code == 422


def test_a_symlinked_client_production_folder_is_refused(run_dir, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    shutil.copyfile(run_dir / "reel.mp4", outside / "reel.mp4")
    linked = run_dir.parent.parent / "linked"
    linked.symlink_to(outside, target_is_directory=True)
    (outside / "run").mkdir()
    shutil.copyfile(run_dir / "reel.mp4", outside / "run" / "reel.mp4")

    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                MEDIA_PROFILE,
                "probe_media",
                {"directory": str(linked / "run"), "file": "reel.mp4"},
            )
        )


def test_a_symlinked_run_folder_is_not_served(fake_renderer, productions):
    async def go():
        async with client() as http:
            assert (await http.post("/clients", json=SECOND_CLIENT)).status_code == 201
            aldisco_id = (await start_reel(http)).json()["run_id"]
            label_id = (await start_reel(http, client_id="test-label")).json()["run_id"]
            label_run = productions / "test-label" / label_id
            shutil.rmtree(label_run)
            label_run.symlink_to(productions / "aldisco" / aldisco_id)
            return await http.get(
                f"{REELS}/{label_id}/files/reel.mp4?client_id=test-label"
            )

    assert asyncio.run(go()).status_code == 404


def test_media_tools_refuse_a_symlinked_run_folder(run_dir, productions):
    linked = productions / "aldisco" / "linked"
    linked.symlink_to(run_dir, target_is_directory=True)

    with pytest.raises(ToolFailed):
        asyncio.run(
            invoke_tool(
                MEDIA_PROFILE,
                "probe_media",
                {"directory": str(linked), "file": "reel.mp4"},
            )
        )
