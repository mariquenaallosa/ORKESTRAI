"""Timed captions, typed or read from an SRT file, burned into the video."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

CAPTION_MAX_LENGTH = 120
MAX_CAPTIONS = 200
MAX_SRT_BYTES = 100 * 1024
TIME_LINE = re.compile(
    r"^(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
# Formatting tags such as <i> or <font color="..."> would be burned in as text.
# Bounded and stopping at "<", so hostile text cannot make it backtrack.
TAG = re.compile(r"</?[A-Za-z][^<>]{0,200}>")


class CaptionError(ValueError):
    pass


class Caption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    end: Annotated[float, Field(allow_inf_nan=False)]
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=CAPTION_MAX_LENGTH
        ),
    ]

    @model_validator(mode="after")
    def _ends_after_start(self) -> "Caption":
        if self.end <= self.start:
            raise ValueError("A caption must end after it starts.")
        return self


def caption_order_error(captions: list[Caption], duration: float) -> str | None:
    """Describe the first caption that overlaps another or outlasts the video."""
    for number, caption in enumerate(captions, start=1):
        if number > 1 and caption.start < captions[number - 2].end:
            return f"Caption {number} starts before caption {number - 1} ends."
        if caption.end > duration:
            return f"Caption {number} must end by {duration:g} s."
    return None


def _seconds(hours: str, minutes: str, seconds: str, millis: str) -> float:
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def parse_srt(text: str) -> list[Caption]:
    """Read an SRT file. Errors name the caption, counted from 1."""
    blocks = [
        block
        for block in re.split(r"\n\s*\n", text.lstrip("\ufeff").replace("\r\n", "\n"))
        if block.strip()
    ]
    if not blocks:
        raise CaptionError("The subtitle file has no captions.")
    if len(blocks) > MAX_CAPTIONS:
        raise CaptionError(f"Use at most {MAX_CAPTIONS} captions.")
    captions: list[Caption] = []
    for number, block in enumerate(blocks, start=1):
        lines = block.strip("\n").split("\n")
        # The numeric counter line is optional in practice.
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        match = TIME_LINE.match(lines[0].strip()) if lines else None
        if match is None:
            raise CaptionError(f"Caption {number}: invalid time line.")
        start = _seconds(*match.groups()[:4])
        end = _seconds(*match.groups()[4:])
        if end <= start:
            raise CaptionError(f"Caption {number}: it must end after it starts.")
        body = "\n".join(
            cleaned for line in lines[1:] if (cleaned := TAG.sub("", line).strip())
        )
        if not body:
            raise CaptionError(f"Caption {number}: it has no text.")
        if len(body) > CAPTION_MAX_LENGTH:
            raise CaptionError(
                f"Caption {number}: the text has more than {CAPTION_MAX_LENGTH} characters."
            )
        if captions and start < captions[-1].end:
            raise CaptionError(
                f"Caption {number}: it starts before caption {number - 1} ends."
            )
        captions.append(Caption(start=start, end=end, text=body))
    return captions


class CaptionList(BaseModel):
    captions: list[Caption]
