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
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.clients import BrandColors, ClientId, Slogan

STUDIO_DIR = Path(__file__).resolve().parents[2] / "remotion-studio"
RENDER_SCRIPT = STUDIO_DIR / "render" / "render.ts"
COMPOSITION = "BrandReel"
# Tests replace this with a stand-in that speaks the same protocol.
RENDER_COMMAND: tuple[str, ...] | None = None
RENDER_TIMEOUT_SECONDS = 600
# How long a stopped render may take to exit before it is killed.
RENDER_STOP_GRACE_SECONDS = 10
EXIT_OK = 0
EXIT_CANCELLED = 3
MAX_ERROR_LENGTH = 500
EXIT_POLL_SECONDS = 0.1

RenderErrorReason = Literal["failed", "timeout", "unavailable"]


class ReelBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: ClientId
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
    ]
    subtitle: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=120)
    ] = ""


class ReelBrand(BaseModel):
    """The active client's brand, from its validated profile."""

    slogan: Slogan
    colors: BrandColors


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
) -> None:
    """Render the reel to `output`, reporting the adapter's real progress.

    Raises RenderCancelled when `cancellation` is set and RenderError when the
    render fails, times out, or cannot start. The process never outlives the
    call.
    """
    if output.exists():
        # Never overwrite an existing file, such as a previous render.
        raise RenderError("failed", "The output file already exists.")
    request = {
        "composition": COMPOSITION,
        "output": str(output),
        "props": {
            **brief.model_dump(include={"title", "subtitle"}),
            **brand.model_dump(),
        },
    }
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
