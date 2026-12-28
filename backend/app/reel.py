"""The create-reel workflow: render a client's brand reel, then verify it."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel

from app.catalog import Catalog, get_catalog
from app.clients import AssetRejected, Client, asset_path
from app.orchestrator.executor import execute_plan
from app.orchestrator.plan import TaskContext, TaskError, TaskSpec, WorkflowDefinition
from app.orchestrator.planner import build_plan
from app.orchestrator.router import Router
from app.render import (
    MUSIC_FILE,
    ReelBrand,
    ReelBrief,
    RenderCancelled,
    RenderError,
    RenderProgress,
)
from app.render import render_reel as default_render
from app.templates import DEFAULT_FORMAT, FORMATS, FormatId
from app.tools import (
    REMOTION_RENDER,
    MediaInfo,
    RenderOutput,
    ToolDenied,
    ToolFailed,
    authorize,
    invoke_tool,
)
from app.workflow import (
    ToolUse,
    WorkflowRun,
    WorkflowStep,
    WorkflowStepEvent,
    workflow_status,
)

VIDEO_PRODUCER = "video-producer"
RENDER_PROVIDER = "remotion"
VIDEO_FILE = "reel.mp4"
THUMBNAIL_FILE = "thumbnail.jpg"
MEDIA_FILES = {VIDEO_FILE: "video/mp4", THUMBNAIL_FILE: "image/jpeg"}
DURATION_TOLERANCE_SECONDS = 0.5

CREATE_REEL = WorkflowDefinition(
    id="create-reel",
    tasks=(
        TaskSpec(id="render", agent=VIDEO_PRODUCER),
        TaskSpec(id="verify", agent=VIDEO_PRODUCER, depends_on=("render",)),
    ),
)


class Renderer(Protocol):
    def __call__(
        self,
        brief: ReelBrief,
        brand: ReelBrand,
        output: Path,
        *,
        on_progress: Callable[[RenderProgress], None],
        cancellation: asyncio.Event | None = None,
        public_files: Sequence[Path] = (),
    ) -> Awaitable[None]: ...


def describe(info: MediaInfo) -> str:
    return (
        f"{info.width}×{info.height}, {info.fps:g} fps, "
        f"{info.duration_seconds:.1f} s, {info.codec}"
    )


def matches_expected_format(
    info: MediaInfo, brief: ReelBrief, format_id: FormatId = DEFAULT_FORMAT
) -> bool:
    """Whether the video has the size, frame rate and length the brief asked for."""
    width, height = FORMATS[format_id]
    expected = {
        "width": width,
        "height": height,
        "fps": float(brief.fps),
        "codec": "h264",
    }
    actual = info.model_dump(include=set(expected))
    return actual == expected and (
        abs(info.duration_seconds - brief.duration_seconds)
        <= DURATION_TOLERANCE_SECONDS
    )


def brief_assets(brief: ReelBrief) -> list[Path]:
    """The client files the render copies as they are. Raises AssetRejected."""
    check_music(brief)
    if brief.logo is None:
        return []
    try:
        return [asset_path(brief.client_id, "logos", brief.logo)]
    except AssetRejected as exc:
        raise AssetRejected(f"Logo not found for this client: {brief.logo}.") from exc


def check_music(brief: ReelBrief) -> None:
    if brief.music is None:
        return
    try:
        asset_path(brief.client_id, "audio", brief.music.file)
    except AssetRejected as exc:
        raise AssetRejected(
            f"Music not found for this client: {brief.music.file}."
        ) from exc


def client_brand(client: Client) -> ReelBrand:
    """The only client context the render gets: its first slogan and colors."""
    return ReelBrand(slogan=client.slogans[0], colors=client.colors)


async def run_create_reel(
    brief: ReelBrief,
    *,
    client: Client,
    run_id: UUID,
    output_dir: Path,
    record_event: Callable[[WorkflowStepEvent], None],
    cancellation: asyncio.Event | None = None,
    catalog: Catalog | None = None,
    render: Renderer = default_render,
) -> WorkflowRun:
    if brief.client_id != client.id:
        raise ValueError("The brief belongs to another client.")
    catalog = catalog or get_catalog()
    profile = catalog.profiles[VIDEO_PRODUCER]
    tool_uses: dict[str, list[ToolUse]] = {task.id: [] for task in CREATE_REEL.tasks}

    def emit(task_id: str, status: str, **details) -> None:
        record_event(
            WorkflowStepEvent(
                run_id=run_id,
                step=task_id,
                status=status,
                timestamp=datetime.now(UTC),
                reason="render_error" if status == "failed" else None,
                skills=list(profile.skills) if status == "started" else None,
            ).model_copy(update=details)
        )

    def record_denial(task_id: str, denial: ToolDenied) -> None:
        tool_uses[task_id].append(
            ToolUse(tool=denial.tool_id, status="denied", reason=denial.reason)
        )
        emit(task_id, "tool_denied", tool=denial.tool_id, reason=denial.reason)

    def record_failure(task_id: str, tool_id: str) -> None:
        tool_uses[task_id].append(ToolUse(tool=tool_id, status="failed"))
        emit(task_id, "tool_failed", tool=tool_id)

    def record_success(task_id: str, tool_id: str, output: BaseModel) -> None:
        tool_uses[task_id].append(
            ToolUse(tool=tool_id, status="completed", output=output.model_dump())
        )
        emit(task_id, "tool_completed", tool=tool_id)

    async def render_video() -> str:
        try:
            authorize(profile, REMOTION_RENDER)
        except ToolDenied as denial:
            record_denial("render", denial)
            raise TaskError from denial
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            public_files = brief_assets(brief)
        except AssetRejected as error:
            # The asset was checked at start, so it changed during the run.
            record_failure("render", REMOTION_RENDER.id)
            raise TaskError from error
        if brief.music is not None:
            await use_tool(
                "render",
                "normalize_audio",
                {
                    "client_id": brief.client_id,
                    "file": brief.music.file,
                    "directory": str(output_dir),
                    "output": MUSIC_FILE,
                    "duration_seconds": brief.duration_seconds,
                },
            )
            public_files.append(output_dir / MUSIC_FILE)
        try:
            await render(
                brief,
                client_brand(client),
                output_dir / VIDEO_FILE,
                on_progress=lambda update: emit(
                    "render", "progress", progress=update.progress
                ),
                cancellation=cancellation,
                public_files=public_files,
            )
        except RenderCancelled:
            # The executor reports the step as cancelled.
            return ""
        except RenderError as error:
            record_failure("render", REMOTION_RENDER.id)
            raise TaskError from error
        record_success("render", REMOTION_RENDER.id, RenderOutput(file=VIDEO_FILE))
        return VIDEO_FILE

    async def use_tool(task_id: str, tool_id: str, payload: dict) -> BaseModel:
        try:
            output = await invoke_tool(profile, tool_id, payload)
        except ToolDenied as denial:
            record_denial(task_id, denial)
            raise TaskError from denial
        except ToolFailed as failure:
            record_failure(task_id, failure.tool_id)
            raise TaskError from failure
        record_success(task_id, tool_id, output)
        return output

    async def verify_video() -> str:
        directory = str(output_dir)
        info = await use_tool(
            "verify", "probe_media", {"directory": directory, "file": VIDEO_FILE}
        )
        assert isinstance(info, MediaInfo)
        if not matches_expected_format(info, brief):
            raise TaskError(f"Unexpected video format: {describe(info)}.")
        if brief.music is not None and info.audio_codec is None:
            raise TaskError("The video has no audio track.")
        await use_tool(
            "verify",
            "make_thumbnail",
            {"directory": directory, "video": VIDEO_FILE, "thumbnail": THUMBNAIL_FILE},
        )
        return describe(info)

    async def produce(context: TaskContext) -> str:
        if context.task_id == "render":
            return await render_video()
        return await verify_video()

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    router = Router({VIDEO_PRODUCER: produce})
    results = await execute_plan(
        build_plan(CREATE_REEL, router.agents),
        router,
        input=brief.stored(),
        on_status=emit,
        cancelled=cancelled,
    )
    steps = [
        WorkflowStep(
            agent=result.task_id,
            status=result.status,
            output=result.output,
            skills=[] if result.status == "skipped" else list(profile.skills),
            tools=tool_uses[result.task_id],
        )
        for result in results
    ]
    return WorkflowRun(
        run_id=run_id,
        provider=RENDER_PROVIDER,
        status="cancelled" if cancelled() else workflow_status(steps),
        steps=steps,
    )
