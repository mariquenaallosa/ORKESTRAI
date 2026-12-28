from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from app.skills import SKILL_NAME_PATTERN, Skill, SkillRegistry

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AgentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=SKILL_NAME_PATTERN)]
    name: NonEmpty
    role: NonEmpty
    skills: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    permissions: dict[str, bool] = {}

    @property
    def granted_permissions(self) -> frozenset[str]:
        return frozenset(name for name, granted in self.permissions.items() if granted)


class ProfileError(ValueError):
    pass


def load_profiles(
    profiles_dir: Path, skills: SkillRegistry, tool_ids: set[str]
) -> dict[str, AgentProfile]:
    """Load agent profiles, failing on any invalid file or unknown assignment."""
    profiles: dict[str, AgentProfile] = {}
    for path in sorted(profiles_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            profile = AgentProfile.model_validate(data)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ProfileError(f"{path.name}: could not read the profile.") from exc
        except ValidationError as exc:
            fields = ", ".join(
                ".".join(str(part) for part in error["loc"]) or "profile"
                for error in exc.errors()
            )
            raise ProfileError(f"{path.name}: invalid fields: {fields}.") from exc
        if profile.id != path.stem:
            raise ProfileError(f"{path.name}: id '{profile.id}' must match the file.")
        for skill_id in profile.skills:
            if skill_id not in skills.skills:
                raise ProfileError(f"{path.name}: unknown skill '{skill_id}'.")
        for tool_id in profile.tools:
            if tool_id not in tool_ids:
                raise ProfileError(f"{path.name}: unknown tool '{tool_id}'.")
        profiles[profile.id] = profile
    return profiles


def profile_skills(profile: AgentProfile, skills: SkillRegistry) -> list[Skill]:
    return [skills.skills[skill_id] for skill_id in profile.skills]
