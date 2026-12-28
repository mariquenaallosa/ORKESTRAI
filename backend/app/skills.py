import re
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

SKILL_FILE = "SKILL.md"
MAX_SKILL_BYTES = 64 * 1024
SKILL_NAME_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class SkillMetadata(BaseModel):
    # Other front matter keys are ignored: a skill only provides instructions
    # and can never grant tools or permissions.
    model_config = ConfigDict(extra="ignore")

    name: Annotated[str, StringConstraints(pattern=SKILL_NAME_PATTERN, max_length=64)]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)
    ]


class Skill(BaseModel):
    id: str
    name: str
    description: str
    instructions: str
    path: str


class SkillIssue(BaseModel):
    id: str
    error: str


class SkillRegistry(BaseModel):
    skills: dict[str, Skill]
    issues: list[SkillIssue]


class SkillFormatError(ValueError):
    pass


_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.DOTALL)


def parse_skill(skill_id: str, text: str, path: str) -> Skill:
    match = _FRONT_MATTER.match(text.replace("\r\n", "\n"))
    if match is None:
        raise SkillFormatError("SKILL.md must start with YAML front matter.")
    try:
        front_matter = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise SkillFormatError("The front matter is not valid YAML.") from exc
    if not isinstance(front_matter, dict):
        raise SkillFormatError("The front matter must be a mapping.")
    try:
        metadata = SkillMetadata.model_validate(front_matter)
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
        raise SkillFormatError(f"Invalid front matter fields: {fields}.") from exc
    if metadata.name != skill_id:
        raise SkillFormatError(
            f"The skill name '{metadata.name}' must match its directory."
        )
    instructions = match.group(2).strip()
    if not instructions:
        raise SkillFormatError("SKILL.md has no instructions.")
    return Skill(
        id=skill_id,
        name=metadata.name,
        description=metadata.description,
        instructions=instructions,
        path=path,
    )


def load_skills(skills_dir: Path) -> SkillRegistry:
    """Load every skill directory, reporting invalid skills instead of failing."""
    skills: dict[str, Skill] = {}
    issues: list[SkillIssue] = []
    directories = sorted(skills_dir.iterdir()) if skills_dir.is_dir() else []
    for directory in directories:
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        skill_file = directory / SKILL_FILE
        relative = f"{skills_dir.name}/{directory.name}/{SKILL_FILE}"
        try:
            if not skill_file.is_file():
                raise SkillFormatError("The directory has no SKILL.md.")
            if skill_file.stat().st_size > MAX_SKILL_BYTES:
                raise SkillFormatError("SKILL.md is larger than 64 KiB.")
            text = skill_file.read_text(encoding="utf-8")
            skills[directory.name] = parse_skill(directory.name, text, relative)
        except (SkillFormatError, OSError, UnicodeDecodeError) as exc:
            message = (
                str(exc)
                if isinstance(exc, SkillFormatError)
                else ("SKILL.md could not be read as UTF-8 text.")
            )
            issues.append(SkillIssue(id=directory.name, error=message))
    return SkillRegistry(skills=skills, issues=issues)
