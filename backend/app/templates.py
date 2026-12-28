"""Video templates and output formats.

They mirror the compositions and formats of the render adapter in
`remotion-studio/render/`. The adapter validates every request again.
"""

from typing import Literal

from pydantic import BaseModel

TemplateId = Literal["BrandReel", "TitleCard", "LowerThird"]
FormatId = Literal["9x16", "4x5", "1x1", "16x9"]
FrameRate = Literal[24, 25, 30]

DEFAULT_TEMPLATE: TemplateId = "BrandReel"
DEFAULT_FORMAT: FormatId = "9x16"
DEFAULT_FPS: FrameRate = 30
DEFAULT_DURATION_SECONDS = 15
MIN_DURATION_SECONDS = 5
MAX_DURATION_SECONDS = 60

FORMATS: dict[FormatId, tuple[int, int]] = {
    "9x16": (1080, 1920),
    "4x5": (1080, 1350),
    "1x1": (1080, 1080),
    "16x9": (1920, 1080),
}


class Template(BaseModel):
    id: TemplateId
    name: str
    description: str
    # Brief fields the template shows, besides the brand's colors.
    fields: list[str]


TEMPLATES: dict[TemplateId, Template] = {
    template.id: template
    for template in (
        Template(
            id="BrandReel",
            name="Brand reel",
            description="Spinning record, title, subtitle and the client's slogan.",
            fields=["title", "subtitle"],
        ),
        Template(
            id="TitleCard",
            name="Title card",
            description="A centered title and text over the brand's colors.",
            fields=["title", "text"],
        ),
        Template(
            id="LowerThird",
            name="Lower third",
            description="A name and role that slide in over the brand background.",
            fields=["name", "role"],
        ),
    )
}


class FormatInfo(BaseModel):
    id: FormatId
    width: int
    height: int


class TemplateCatalog(BaseModel):
    templates: list[Template]
    formats: list[FormatInfo]
    frame_rates: list[int]
    min_duration_seconds: int
    max_duration_seconds: int


def catalog() -> TemplateCatalog:
    return TemplateCatalog(
        templates=list(TEMPLATES.values()),
        formats=[
            FormatInfo(id=format_id, width=width, height=height)
            for format_id, (width, height) in FORMATS.items()
        ],
        frame_rates=[24, 25, 30],
        min_duration_seconds=MIN_DURATION_SECONDS,
        max_duration_seconds=MAX_DURATION_SECONDS,
    )
