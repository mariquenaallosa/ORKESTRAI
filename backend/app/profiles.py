from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.providers import PROVIDER_IDS
from app.skills import SKILL_NAME_PATTERN, Skill, SkillRegistry

NonEmpty = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
AgentId = Annotated[str, StringConstraints(pattern=SKILL_NAME_PATTERN, max_length=40)]
# Model names such as "llama3.2:3b" or "library/qwen2.5:7b". The model is
# only passed to the selected provider; it is never used to build a path.
ModelName = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
]
Provider = Literal["simulated", "ollama", "openai-compatible"]
PROVIDERS: tuple[Provider, ...] = ("simulated", "ollama", "openai-compatible")
assert PROVIDERS == PROVIDER_IDS
AgentStatus = Literal["active", "disabled"]


class AgentLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # The timeout applies to each provider call; retries repeat a call that
    # failed with a provider error.
    max_retries: Annotated[int, Field(ge=0, le=5)] = 0
    timeout_seconds: Annotated[int, Field(ge=1, le=3600)] = 90


class AgentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: AgentId
    name: NonEmpty
    role: NonEmpty
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    instructions: Annotated[str, StringConstraints(max_length=20000)] = ""
    provider: Provider = "simulated"
    # None uses the provider's default model.
    model: ModelName | None = None
    skills: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    permissions: dict[str, bool] = {}
    limits: AgentLimits = AgentLimits()
    status: AgentStatus = "active"
    version: Annotated[int, Field(ge=1)] = 1

    @model_validator(mode="after")
    def check_model(self) -> "AgentProfile":
        # OpenAI-compatible servers have no default model to fall back on.
        if self.provider == "openai-compatible" and self.model is None:
            raise ValueError("An openai-compatible agent needs a model.")
        return self

    @property
    def granted_permissions(self) -> frozenset[str]:
        return frozenset(name for name, granted in self.permissions.items() if granted)


class ProfileError(ValueError):
    pass


def assignment_errors(
    profile: AgentProfile,
    skills: SkillRegistry,
    tool_ids: set[str],
    permission_names: set[str],
) -> list[str]:
    """Return why a profile's skills, tools or permissions are not usable."""
    errors = []
    for skill_id in profile.skills:
        if skill_id not in skills.skills:
            errors.append(f"unknown skill '{skill_id}'")
    for tool_id in profile.tools:
        if tool_id not in tool_ids:
            errors.append(f"unknown tool '{tool_id}'")
    for permission in profile.permissions:
        if permission not in permission_names:
            errors.append(f"unknown permission '{permission}'")
    for label, items in (("skill", profile.skills), ("tool", profile.tools)):
        if len(set(items)) != len(items):
            errors.append(f"repeated {label}")
    return errors


def validation_message(exc: ValidationError) -> str:
    fields = ", ".join(
        ".".join(str(part) for part in error["loc"]) or "profile"
        for error in exc.errors()
    )
    return f"invalid fields: {fields}."


def read_profile(path: Path) -> AgentProfile:
    if path.is_symlink():
        raise ProfileError(f"{path.name}: must not be a symbolic link.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return AgentProfile.model_validate(data)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ProfileError(f"{path.name}: could not read the profile.") from exc
    except ValidationError as exc:
        raise ProfileError(f"{path.name}: {validation_message(exc)}") from exc


def load_profiles(
    profiles_dir: Path,
    skills: SkillRegistry,
    tool_ids: set[str],
    permission_names: set[str],
) -> dict[str, AgentProfile]:
    """Load agent profiles, failing on any invalid file or unknown assignment."""
    profiles: dict[str, AgentProfile] = {}
    for path in sorted(profiles_dir.glob("*.yaml")):
        profile = read_profile(path)
        if profile.id != path.stem:
            raise ProfileError(f"{path.name}: id '{profile.id}' must match the file.")
        errors = assignment_errors(profile, skills, tool_ids, permission_names)
        if errors:
            raise ProfileError(f"{path.name}: {errors[0]}.")
        profiles[profile.id] = profile
    return profiles


def profile_skills(profile: AgentProfile, skills: SkillRegistry) -> list[Skill]:
    return [skills.skills[skill_id] for skill_id in profile.skills]
