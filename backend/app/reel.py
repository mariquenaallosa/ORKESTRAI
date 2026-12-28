"""The create-reel workflow: render a client's brand reel, then verify it."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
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
    WorkflowRunSummary,
    WorkflowStep,
    WorkflowStepEvent,
    workflow_status,
)

VIDEO_PRODUCER = "video-producer"
RENDER_PROVIDER = "remotion"
VIDEO_FILE = "reel.mp4"
THUMBNAIL_FILE = "thumbnail.jpg"
DURATION_TOLERANCE_SECONDS = 0.5


@dataclass(frozen=True)
class Production:
    """One format of a run: its steps and the files they write."""

    format_id: FormatId
    render_step: str
    verify_step: str
    video: str
    thumbnail: str


def productions(formats: Sequence[FormatId]) -> list[Production]:
    """A single format keeps the original step and file names."""
    if len(formats) == 1:
        return [Production(formats[0], "render", "verify", VIDEO_FILE, THUMBNAIL_FILE)]
    return [
        Production(
            format_id,
            f"render-{format_id}",
            f"verify-{format_id}",
            f"reel-{format_id}.mp4",
            f"thumbnail-{format_id}.jpg",
        )
        for format_id in formats
    ]


def reel_definition(formats: Sequence[FormatId]) -> WorkflowDefinition:
    """Render and verify each format in turn; a failed format skips only its check."""
    return WorkflowDefinition(
        id="create-reel",
        tasks=tuple(
            task
            for production in productions(formats)
            for task in (
                TaskSpec(id=production.render_step, agent=VIDEO_PRODUCER),
                TaskSpec(
                    id=production.verify_step,
                    agent=VIDEO_PRODUCER,
                    depends_on=(production.render_step,),
                ),
            )
        ),
    )


# Every file name a run can serve, with its media type.
MEDIA_FILES = {
    name: media_type
    for production in productions([DEFAULT_FORMAT]) + productions(list(FORMATS))
    for name, media_type in (
        (production.video, "video/mp4"),
        (production.thumbnail, "image/jpeg"),
    )
}

# The single-format workflow, shown as the built-in graph.
CREATE_REEL = reel_definition([DEFAULT_FORMAT])


class ReelRunSummary(WorkflowRunSummary):
    title: str
    campaign: str
    formats: list[str]


def reel_summary(
    run_id: UUID, status: str, provider: str, brief: str
) -> ReelRunSummary:
    """Summarize a finished run from its stored brief, old briefs included."""
    try:
        data = json.loads(brief)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return ReelRunSummary(
        run_id=run_id,
        status=status,
        provider=provider,
        title=str(data.get("title", "")),
        campaign=str(data.get("campaign", "")),
        formats=[str(f) for f in formats]
        if isinstance(formats := data.get("formats"), list) and formats
        else [DEFAULT_FORMAT],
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
        format_id: FormatId = DEFAULT_FORMAT,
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
    definition = reel_definition(brief.formats)
    by_step = {
        step: production
        for production in productions(brief.formats)
        for step in (production.render_step, production.verify_step)
    }
    tool_uses: dict[str, list[ToolUse]] = {task.id: [] for task in definition.tasks}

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

    async def render_video(production: Production) -> str:
        step = production.render_step
        try:
            authorize(profile, REMOTION_RENDER)
        except ToolDenied as denial:
            record_denial(step, denial)
            raise TaskError from denial
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            public_files = brief_assets(brief)
        except AssetRejected as error:
            # The asset was checked at start, so it changed during the run.
            record_failure(step, REMOTION_RENDER.id)
            raise TaskError from error
        if brief.music is not None:
            music = output_dir / MUSIC_FILE
            # Normalized once; later formats reuse the same track.
            if not music.exists():
                await use_tool(
                    step,
                    "normalize_audio",
                    {
                        "client_id": brief.client_id,
                        "file": brief.music.file,
                        "directory": str(output_dir),
                        "output": MUSIC_FILE,
                        "duration_seconds": brief.duration_seconds,
                    },
                )
            public_files.append(music)
        try:
            await render(
                brief,
                client_brand(client),
                output_dir / production.video,
                on_progress=lambda update: emit(
                    step, "progress", progress=update.progress
                ),
                cancellation=cancellation,
                format_id=production.format_id,
                public_files=public_files,
            )
        except RenderCancelled:
            # The executor reports the step as cancelled.
            return ""
        except RenderError as error:
            record_failure(step, REMOTION_RENDER.id)
            raise TaskError from error
        record_success(step, REMOTION_RENDER.id, RenderOutput(file=production.video))
        return production.video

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

    async def verify_video(production: Production) -> str:
        step = production.verify_step
        directory = str(output_dir)
        info = await use_tool(
            step, "probe_media", {"directory": directory, "file": production.video}
        )
        assert isinstance(info, MediaInfo)
        if not matches_expected_format(info, brief, production.format_id):
            raise TaskError(f"Unexpected video format: {describe(info)}.")
        if brief.music is not None and info.audio_codec is None:
            raise TaskError("The video has no audio track.")
        await use_tool(
            step,
            "make_thumbnail",
            {
                "directory": directory,
                "video": production.video,
                "thumbnail": production.thumbnail,
            },
        )
        return describe(info)

    async def produce(context: TaskContext) -> str:
        production = by_step[context.task_id]
        if context.task_id == production.render_step:
            return await render_video(production)
        return await verify_video(production)

    def cancelled() -> bool:
        return cancellation is not None and cancellation.is_set()

    router = Router({VIDEO_PRODUCER: produce})
    results = await execute_plan(
        build_plan(definition, router.agents),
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
