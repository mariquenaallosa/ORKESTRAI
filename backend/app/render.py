"""Run the Node render adapter in `remotion-studio/` and follow its progress.

The adapter reads one JSON request on stdin and writes JSON Lines events on
stdout. The process is started from a fixed argument list, never through a
shell, so request text is only ever data.
"""

import asyncio
import contextlib
import json
import os
import shutil
import signal
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.captions import MAX_CAPTIONS, Caption, caption_order_error
from app.clients import BrandColors, ClientId, Slogan
from app.templates import (
    DEFAULT_DURATION_SECONDS,
    DEFAULT_FORMAT,
    DEFAULT_FPS,
    DEFAULT_TEMPLATE,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    FormatId,
    FrameRate,
    TemplateId,
)

STUDIO_DIR = Path(__file__).resolve().parents[2] / "remotion-studio"
RENDER_SCRIPT = STUDIO_DIR / "render" / "render.ts"
# Tests replace this with a stand-in that speaks the same protocol.
RENDER_COMMAND: tuple[str, ...] | None = None
RENDER_TIMEOUT_SECONDS = 600
PREVIEW_TIMEOUT_SECONDS = 120
# How long a stopped render may take to exit before it is killed.
RENDER_STOP_GRACE_SECONDS = 10
EXIT_OK = 0
EXIT_CANCELLED = 3
MAX_ERROR_LENGTH = 500
EXIT_POLL_SECONDS = 0.1

RenderErrorReason = Literal["failed", "timeout", "unavailable"]


def _text(max_length: int, min_length: int = 0):
    return Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=min_length, max_length=max_length
        ),
    ]


# A file name from the client's logos, never a path.
LogoName = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*\.(?i:png|svg|jpe?g|webp)$",
        max_length=100,
    ),
]


AudioName = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*\.(?i:mp3|wav|m4a|flac)$",
        max_length=100,
    ),
]
# Recorded with the run whenever music is used.
RIGHTS_CONFIRMATION = "Tengo los derechos de uso de este audio"
# The normalized track's name in the run folder and the render's public folder.
MUSIC_FILE = "music.wav"


class Music(BaseModel):
    """A track from the client's audio assets, played under the video."""

    model_config = ConfigDict(extra="forbid")

    file: AudioName
    volume: Annotated[float, Field(ge=0, le=1)] = 0.8
    fade_seconds: Annotated[float, Field(ge=0, le=5)] = 1.0
    rights_confirmation: str | None = None

    @model_validator(mode="after")
    def _rights_confirmed(self) -> "Music":
        if self.rights_confirmation != RIGHTS_CONFIRMATION:
            raise ValueError(f'To use music, confirm: "{RIGHTS_CONFIRMATION}".')
        return self


class ReelBrief(BaseModel):
    """What to produce. Only `client_id` and `title` are required."""

    model_config = ConfigDict(extra="forbid")

    client_id: ClientId
    # The production's title; BrandReel and TitleCard also show it.
    title: _text(60, min_length=1)
    subtitle: _text(120) = ""
    template: TemplateId = DEFAULT_TEMPLATE
    text: _text(200) = ""
    name: _text(60) = ""
    role: _text(80) = ""
    fps: FrameRate = DEFAULT_FPS
    duration_seconds: Annotated[
        int, Field(ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS)
    ] = DEFAULT_DURATION_SECONDS
    logo: LogoName | None = None
    captions: Annotated[list[Caption], Field(max_length=MAX_CAPTIONS)] = []
    music: Music | None = None
    # Every format is rendered in the same run, in this order.
    formats: Annotated[list[FormatId], Field(min_length=1, max_length=4)] = [
        DEFAULT_FORMAT
    ]
    # Groups productions on the Creative page.
    campaign: _text(60) = ""

    @model_validator(mode="after")
    def _template_fields(self) -> "ReelBrief":
        if self.template == "LowerThird" and not self.name:
            raise ValueError("A lower third needs a name.")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("Each format can be chosen once.")
        if error := caption_order_error(self.captions, self.duration_seconds):
            raise ValueError(error)
        return self

    def stored(self) -> str:
        """The brief as saved with the run, without fields left at their default."""
        return self.model_dump_json(exclude_defaults=True)


class ReelBrand(BaseModel):
    """The active client's brand, from its validated profile."""

    slogan: Slogan
    colors: BrandColors


def template_props(brief: ReelBrief, brand: ReelBrand) -> dict:
    """The props the brief's composition takes, with the client's brand."""
    colors = brand.colors.model_dump()
    if brief.template == "TitleCard":
        props = {"title": brief.title, "text": brief.text, "colors": colors}
    elif brief.template == "LowerThird":
        props = {"name": brief.name, "role": brief.role, "colors": colors}
    else:
        props = {
            "title": brief.title,
            "subtitle": brief.subtitle,
            "slogan": brand.slogan,
            "colors": colors,
        }
    if brief.logo:
        props["logo"] = brief.logo
    if brief.captions:
        props["captions"] = [caption.model_dump() for caption in brief.captions]
    if brief.music:
        props["music"] = {
            "file": MUSIC_FILE,
            "volume": brief.music.volume,
            "fadeSeconds": brief.music.fade_seconds,
        }
    return props


def render_request(
    brief: ReelBrief,
    brand: ReelBrand,
    output: Path,
    format_id: FormatId,
    public_dir: Path | None = None,
    *,
    still_frame: int | None = None,
) -> dict:
    """The adapter request: a video, or one PNG frame when `still_frame` is set."""
    props = template_props(brief, brand)
    still = {}
    if still_frame is not None:
        still = {"mode": "still", "frame": still_frame}
        # A still has no sound.
        props.pop("music", None)
    return {
        **still,
        "composition": brief.template,
        "output": str(output),
        **({"publicDir": str(public_dir)} if public_dir else {}),
        "format": format_id,
        "fps": brief.fps,
        "durationSeconds": brief.duration_seconds,
        "props": props,
    }


class PreviewRequest(BaseModel):
    """One frame of a brief, rendered as PNG without making the video."""

    model_config = ConfigDict(extra="forbid")

    brief: ReelBrief
    # The brief's first format when omitted.
    format: FormatId | None = None
    seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 3

    @model_validator(mode="after")
    def _within_the_video(self) -> "PreviewRequest":
        if self.seconds >= self.brief.duration_seconds:
            raise ValueError("The preview time must be within the video.")
        if self.format is not None and self.format not in self.brief.formats:
            raise ValueError("Preview one of the brief's formats.")
        return self

    @property
    def format_id(self) -> FormatId:
        return self.format or self.brief.formats[0]

    @property
    def frame(self) -> int:
        last = self.brief.duration_seconds * self.brief.fps - 1
        return min(round(self.seconds * self.brief.fps), last)


class RenderProgress(BaseModel):
    progress: Annotated[float, Field(ge=0, le=1)]
    rendered_frames: int = Field(alias="renderedFrames")
    encoded_frames: int = Field(alias="encodedFrames")
    total_frames: int = Field(alias="totalFrames")


class RenderError(Exception):
    def __init__(self, reason: RenderErrorReason, message: str | None = None) -> None:
        super().__init__(f"Render {reason}: {message or 'no details'}.")
        self.reason = reason
        self.message = message


class RenderCancelled(Exception):
    pass


def render_command() -> tuple[str, ...]:
    if RENDER_COMMAND is not None:
        return RENDER_COMMAND
    return (shutil.which("node") or "node", str(RENDER_SCRIPT))


async def _stop(process: asyncio.subprocess.Process) -> None:
    """Ask the adapter to stop, then kill its whole process group if it lingers."""
    if process.returncode is not None:
        _kill_group(process)
        return
    with contextlib.suppress(ProcessLookupError):
        process.send_signal(signal.SIGTERM)
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(process.wait(), RENDER_STOP_GRACE_SECONDS)
    _kill_group(process)
    await process.wait()


async def _exited(process: asyncio.subprocess.Process) -> int:
    """Return the adapter's exit code as soon as it exits.

    Process.wait() also waits for every pipe to close, which a child left
    behind can delay indefinitely, so poll the return code instead.
    """
    while process.returncode is None:
        await asyncio.sleep(EXIT_POLL_SECONDS)
    return process.returncode


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill the adapter's process group, including a browser it left behind."""
    # The adapter runs in its own session, so its group ID is its PID.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


async def render_reel(
    brief: ReelBrief,
    brand: ReelBrand,
    output: Path,
    *,
    on_progress: Callable[[RenderProgress], None],
    cancellation: asyncio.Event | None = None,
    timeout: float | None = None,
    format_id: FormatId = DEFAULT_FORMAT,
    public_files: Sequence[Path] = (),
) -> None:
    """Render the reel to `output`, reporting the adapter's real progress.

    `public_files`, such as the logo, are copied to a temporary folder the
    composition reads; the originals are only read. Raises RenderCancelled
    when `cancellation` is set and RenderError when the render fails, times
    out, or cannot start. The process never outlives the call.
    """
    if output.exists():
        # Never overwrite an existing file, such as a previous render.
        raise RenderError("failed", "The output file already exists.")
    with _public_dir(public_files) as public_dir:
        await _render(
            render_request(brief, brand, output, format_id, public_dir),
            output,
            on_progress=on_progress,
            cancellation=cancellation,
            timeout=timeout,
        )


async def render_still(
    brief: ReelBrief,
    brand: ReelBrand,
    output: Path,
    *,
    format_id: FormatId,
    frame: int,
    public_files: Sequence[Path] = (),
    timeout: float = PREVIEW_TIMEOUT_SECONDS,
) -> None:
    """Render one frame of the brief to the PNG `output`. Raises RenderError."""
    if output.exists():
        raise RenderError("failed", "The output file already exists.")
    with _public_dir(public_files) as public_dir:
        await _render(
            render_request(
                brief, brand, output, format_id, public_dir, still_frame=frame
            ),
            output,
            on_progress=lambda _: None,
            cancellation=None,
            timeout=timeout,
        )


@contextlib.contextmanager
def _public_dir(public_files: Sequence[Path]) -> Iterator[Path | None]:
    """Copy the files to a temporary folder for the render, removed afterwards."""
    if not public_files:
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="orkestrai-public-") as folder:
        public_dir = Path(folder)
        for source in public_files:
            shutil.copyfile(source, public_dir / source.name)
        yield public_dir


async def _render(
    request: dict,
    output: Path,
    *,
    on_progress: Callable[[RenderProgress], None],
    cancellation: asyncio.Event | None,
    timeout: float | None,
) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            *render_command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            # Adapter logs go to the server's stderr for diagnosis.
            stderr=None,
            cwd=STUDIO_DIR if STUDIO_DIR.is_dir() else None,
            start_new_session=True,
        )
    except OSError as exc:
        raise RenderError("unavailable", "The render runtime could not start.") from exc

    completed = False
    error_message: str | None = None

    def handle(line: bytes) -> None:
        nonlocal completed, error_message
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "progress":
            with contextlib.suppress(ValidationError):
                on_progress(RenderProgress.model_validate(event))
        elif kind == "completed":
            completed = True
        elif kind == "error" and isinstance(event.get("message"), str):
            error_message = event["message"][:MAX_ERROR_LENGTH]

    async def read_events() -> None:
        assert process.stdout is not None
        async for line in process.stdout:
            handle(line)

    async def consume() -> int:
        assert process.stdin is not None
        process.stdin.write(json.dumps(request).encode())
        with contextlib.suppress(ConnectionError):
            await process.stdin.drain()
        process.stdin.close()
        reader = asyncio.create_task(read_events())
        try:
            exit_code = await _exited(process)
            # Kill anything the adapter left behind, which could otherwise
            # keep stdout open and the reader waiting.
            _kill_group(process)
            await reader
            await process.wait()
        finally:
            reader.cancel()
        return exit_code

    consumer = asyncio.create_task(consume())
    waiters: set[asyncio.Task] = {consumer}
    cancel_waiter = None
    if cancellation is not None:
        cancel_waiter = asyncio.create_task(cancellation.wait())
        waiters.add(cancel_waiter)
    try:
        exit_code = await _follow(consumer, waiters, cancellation, timeout, process)
    except BaseException:
        # Remove a partial file; it did not exist before this render.
        output.unlink(missing_ok=True)
        raise
    finally:
        if cancel_waiter is not None:
            cancel_waiter.cancel()
        if process.returncode is None:
            # Reached when the caller itself is cancelled, such as at shutdown.
            await asyncio.shield(_stop(process))

    if (
        exit_code == EXIT_CANCELLED
        and cancellation is not None
        and cancellation.is_set()
    ):
        output.unlink(missing_ok=True)
        raise RenderCancelled
    if exit_code != EXIT_OK or not completed or not output.is_file():
        output.unlink(missing_ok=True)
        raise RenderError("failed", error_message)


async def _follow(
    consumer: asyncio.Task,
    waiters: set[asyncio.Task],
    cancellation: asyncio.Event | None,
    timeout: float | None,
    process: asyncio.subprocess.Process,
) -> int:
    """Wait for the adapter to exit, stopping it on cancellation or timeout."""
    done, _ = await asyncio.wait(
        waiters,
        timeout=timeout or RENDER_TIMEOUT_SECONDS,
        return_when=asyncio.FIRST_COMPLETED,
    )
    if consumer in done:
        return consumer.result()
    await _stop(process)
    consumer.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await consumer
    if cancellation is not None and cancellation.is_set():
        raise RenderCancelled
    raise RenderError("timeout", "The render took too long.")
