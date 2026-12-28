import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints, ValidationError

from app.profiles import AgentProfile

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
    run: Callable[[Any], BaseModel]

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

TOOLS: dict[str, ToolSpec] = {TEXT_STATS.id: TEXT_STATS}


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
    try:
        request = tool.input_model.model_validate(payload)
        output = await asyncio.wait_for(
            asyncio.to_thread(tool.run, request), tool.timeout_seconds
        )
        return tool.output_model.model_validate(output)
    except (ValidationError, TimeoutError) as exc:
        raise ToolFailed(tool_id) from exc
