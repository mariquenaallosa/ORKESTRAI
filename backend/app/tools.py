import asyncio
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.clients import CLIENT_ID_PATTERN, AssetRejected, ClientId, asset_path
from app.profiles import AgentProfile
from app.render import RENDER_TIMEOUT_SECONDS, ReelBrief

DenialReason = Literal["not_assigned", "missing_permission"]


@dataclass(frozen=True)
class ToolSpec:
    id: str
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    permissions: frozenset[str]
    timeout_seconds: float
    # None for a tool that runs through its own adapter, such as a render with
    # progress and cancellation. Profiles still authorize it like any tool.
    run: Callable[[Any], BaseModel] | None

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "permissions": sorted(self.permissions),
            "timeout_seconds": self.timeout_seconds,
            "input_schema": self.input_model.model_json_schema(),
            "output_schema": self.output_model.model_json_schema(),
        }


class ToolDenied(Exception):
    def __init__(self, tool_id: str, reason: DenialReason) -> None:
        super().__init__(f"Tool '{tool_id}' denied: {reason}.")
        self.tool_id = tool_id
        self.reason = reason


class ToolFailed(Exception):
    def __init__(self, tool_id: str) -> None:
        super().__init__(f"Tool '{tool_id}' failed.")
        self.tool_id = tool_id


class ToolRunError(Exception):
    """A tool could not produce its output, such as a failed external command."""


class TextStatsInput(BaseModel):
    text: Annotated[str, StringConstraints(max_length=100_000)]


class TextStatsOutput(BaseModel):
    words: int
    characters: int
    lines: int


def text_stats(request: TextStatsInput) -> TextStatsOutput:
    return TextStatsOutput(
        words=len(request.text.split()),
        characters=len(request.text),
        lines=len(request.text.splitlines()) if request.text else 0,
    )


TEXT_STATS = ToolSpec(
    id="text_stats",
    name="Text statistics",
    description="Count the words, characters, and lines in a text.",
    input_model=TextStatsInput,
    output_model=TextStatsOutput,
    permissions=frozenset({"analyze_text"}),
    timeout_seconds=5,
    run=text_stats,
)

# Media tools only take plain file names, so they cannot leave the directory
# the workflow gives them.
MediaFileName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*\.mp4$")]
ImageFileName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*\.jpg$")]
AudioFileName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*\.wav$")]
# Streaming platforms play music at about -14 LUFS.
TARGET_LOUDNESS_LUFS = -14
MEDIA_COMMAND_TIMEOUT = 30
# Media tools only work inside a run directory under this root. Each
# create-reel run writes its files to PRODUCTIONS_DIR/<client_id>/<run_id>/.
PRODUCTIONS_DIR = Path(__file__).resolve().parents[1] / "data" / "productions"


def production_dir(client_id: str, run_id: UUID) -> Path:
    """Return a run's folder inside its client's productions."""
    if not re.fullmatch(CLIENT_ID_PATTERN, client_id):
        raise ValueError("Invalid client id.")
    return PRODUCTIONS_DIR / client_id / str(run_id)


class ProbeMediaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    directory: str
    file: MediaFileName


class MediaInfo(BaseModel):
    width: int
    height: int
    fps: float
    duration_seconds: float
    codec: str
    # None when the file has no audio stream.
    audio_codec: str | None = None


class ThumbnailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    directory: str
    video: MediaFileName
    thumbnail: ImageFileName


class ThumbnailOutput(BaseModel):
    file: str


class NormalizeAudioInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: ClientId
    # One of the client's audio assets, by file name.
    file: str
    directory: str
    output: AudioFileName
    duration_seconds: Annotated[int, Field(ge=1, le=600)]


class NormalizeAudioOutput(BaseModel):
    file: str


class RenderOutput(BaseModel):
    file: str


def _executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ToolRunError(f"{name} is not installed.")
    return path


def _media_path(directory: str, name: str) -> Path:
    """Return a file path inside a run directory, refusing anything else."""
    root = PRODUCTIONS_DIR.resolve()
    given = Path(os.path.abspath(directory))
    folder = given.resolve()
    client = folder.parent
    if (
        # A symlinked run or client folder could point into another client.
        given.is_symlink()
        or given.parent.is_symlink()
        or client.parent != root
        or not re.fullmatch(CLIENT_ID_PATTERN, client.name)
        or not folder.is_dir()
    ):
        raise ToolRunError("The media directory is not a production directory.")
    path = folder / name
    if path.is_symlink():
        raise ToolRunError("Media files cannot be symbolic links.")
    return path


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=MEDIA_COMMAND_TIMEOUT,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolRunError(f"{Path(command[0]).name} failed.") from exc
    return result.stdout


def probe_media(request: ProbeMediaInput) -> MediaInfo:
    path = _media_path(request.directory, request.file)
    if not path.is_file():
        raise ToolRunError("The media file does not exist.")
    output = _run(
        [
            _executable("ffprobe"),
            "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate",
            "-show_entries", "format=duration",
            "-of", "json",
            str(path),
        ]
    )  # fmt: skip
    try:
        data = json.loads(output)
        streams = data["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
        return MediaInfo(
            width=video["width"],
            height=video["height"],
            fps=round(float(Fraction(video["r_frame_rate"])), 3),
            duration_seconds=round(float(data["format"]["duration"]), 3),
            codec=video["codec_name"],
            audio_codec=audio["codec_name"] if audio else None,
        )
    except (ValueError, KeyError, StopIteration, ZeroDivisionError) as exc:
        raise ToolRunError("ffprobe returned an unexpected result.") from exc


def make_thumbnail(request: ThumbnailInput) -> ThumbnailOutput:
    video = _media_path(request.directory, request.video)
    thumbnail = _media_path(request.directory, request.thumbnail)
    if not video.is_file():
        raise ToolRunError("The video does not exist.")
    # Never overwrite a file. FFmpeg's -n also refuses, but FFmpeg 6.1 still
    # exits with status 0 when it does, so check first.
    if thumbnail.exists():
        raise ToolRunError("The thumbnail already exists.")
    _run(
        [
            _executable("ffmpeg"),
            "-v", "error", "-n",
            "-ss", "3",
            "-i", str(video),
            "-frames:v", "1",
            "-vf", "scale=360:-2",
            str(thumbnail),
        ]
    )  # fmt: skip
    if not thumbnail.is_file():
        raise ToolRunError("ffmpeg did not write the thumbnail.")
    return ThumbnailOutput(file=request.thumbnail)


def normalize_audio(request: NormalizeAudioInput) -> NormalizeAudioOutput:
    """Write a loudness-normalized copy of a client's track; the original is only read."""
    try:
        source = asset_path(request.client_id, "audio", request.file)
    except (AssetRejected, LookupError) as exc:
        raise ToolRunError("The audio asset does not exist.") from exc
    output = _media_path(request.directory, request.output)
    # The run folder is PRODUCTIONS_DIR/<client_id>/<run_id>/; never mix clients.
    if output.parent.parent.name != request.client_id:
        raise ToolRunError("The run belongs to another client.")
    if output.exists():
        raise ToolRunError("The normalized audio already exists.")
    _run(
        [
            _executable("ffmpeg"),
            "-v", "error", "-n",
            # Read only the part the video uses.
            "-t", str(request.duration_seconds),
            "-i", str(source),
            "-vn",
            "-af", f"loudnorm=I={TARGET_LOUDNESS_LUFS}:TP=-1.5:LRA=11",
            "-ar", "48000",
            "-c:a", "pcm_s16le",
            str(output),
        ]
    )  # fmt: skip
    if not output.is_file():
        raise ToolRunError("ffmpeg did not write the normalized audio.")
    return NormalizeAudioOutput(file=request.output)


REMOTION_RENDER = ToolSpec(
    id="remotion_render",
    name="Remotion render",
    description="Render a video composition to MP4 with Remotion.",
    input_model=ReelBrief,
    output_model=RenderOutput,
    permissions=frozenset({"render_video"}),
    timeout_seconds=RENDER_TIMEOUT_SECONDS,
    run=None,
)

PROBE_MEDIA = ToolSpec(
    id="probe_media",
    name="Probe media",
    description="Read a video's size, frame rate, duration, and codec with FFprobe.",
    input_model=ProbeMediaInput,
    output_model=MediaInfo,
    permissions=frozenset({"read_media"}),
    timeout_seconds=MEDIA_COMMAND_TIMEOUT,
    run=probe_media,
)

MAKE_THUMBNAIL = ToolSpec(
    id="make_thumbnail",
    name="Make thumbnail",
    description="Save one frame of a video as a JPEG thumbnail with FFmpeg.",
    input_model=ThumbnailInput,
    output_model=ThumbnailOutput,
    permissions=frozenset({"read_media", "write_media"}),
    timeout_seconds=MEDIA_COMMAND_TIMEOUT,
    run=make_thumbnail,
)

NORMALIZE_AUDIO = ToolSpec(
    id="normalize_audio",
    name="Normalize audio",
    description=(
        f"Write a copy of a client's audio track at {TARGET_LOUDNESS_LUFS} LUFS "
        "with FFmpeg loudnorm."
    ),
    input_model=NormalizeAudioInput,
    output_model=NormalizeAudioOutput,
    permissions=frozenset({"read_media", "write_media"}),
    timeout_seconds=MEDIA_COMMAND_TIMEOUT,
    run=normalize_audio,
)

TOOLS: dict[str, ToolSpec] = {
    tool.id: tool
    for tool in (
        TEXT_STATS,
        REMOTION_RENDER,
        PROBE_MEDIA,
        MAKE_THUMBNAIL,
        NORMALIZE_AUDIO,
    )
}


def authorize(profile: AgentProfile, tool: ToolSpec) -> None:
    """Raise ToolDenied unless the profile lists the tool and grants its permissions."""
    if tool.id not in profile.tools:
        raise ToolDenied(tool.id, "not_assigned")
    if not tool.permissions <= profile.granted_permissions:
        raise ToolDenied(tool.id, "missing_permission")


async def invoke_tool(
    profile: AgentProfile,
    tool_id: str,
    payload: dict[str, Any],
    tools: dict[str, ToolSpec] = TOOLS,
) -> BaseModel:
    tool = tools.get(tool_id)
    if tool is None:
        raise ToolDenied(tool_id, "not_assigned")
    authorize(profile, tool)
    if tool.run is None:
        raise ToolFailed(tool_id)
    try:
        request = tool.input_model.model_validate(payload)
        output = await asyncio.wait_for(
            asyncio.to_thread(tool.run, request), tool.timeout_seconds
        )
        return tool.output_model.model_validate(output)
    except (ValidationError, TimeoutError, ToolRunError) as exc:
        raise ToolFailed(tool_id) from exc
