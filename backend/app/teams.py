"""Teams group existing agents. They are configuration only and run nothing."""

import re
import threading
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.agent_admin import write_config_file
from app.catalog import get_catalog
from app.profiles import AgentId, NonEmpty, validation_message
from app.skills import SKILL_NAME_PATTERN

TEAMS_DIR = Path(__file__).resolve().parents[1] / "config" / "teams"
_lock = threading.Lock()


class Team(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: AgentId
    name: NonEmpty
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    members: Annotated[tuple[AgentId, ...], Field(min_length=1, max_length=50)]


class TeamIssue(BaseModel):
    file: str
    error: str


class TeamList(BaseModel):
    teams: list[Team]
    issues: list[TeamIssue]


class TeamNotFound(LookupError):
    pass


class TeamExists(Exception):
    pass


class TeamInvalid(ValueError):
    pass


class TeamFileError(ValueError):
    pass


def _team_path(team_id: str, *, create_folder: bool = False) -> Path:
    if not re.fullmatch(SKILL_NAME_PATTERN, team_id) or len(team_id) > 40:
        raise TeamNotFound(team_id)
    if TEAMS_DIR.is_symlink():
        raise TeamFileError("The teams folder must not be a symbolic link.")
    if create_folder:
        TEAMS_DIR.mkdir(exist_ok=True)
    return TEAMS_DIR.resolve() / f"{team_id}.yaml"


def _read_team(path: Path) -> Team:
    if path.is_symlink():
        raise TeamFileError(f"{path.name}: must not be a symbolic link.")
    try:
        team = Team.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise TeamFileError(f"{path.name}: could not read the team.") from exc
    except ValidationError as exc:
        raise TeamFileError(f"{path.name}: {validation_message(exc)}") from exc
    if team.id != path.stem:
        raise TeamFileError(f"{path.name}: id '{team.id}' must match the file.")
    return team


def _validate(team: Team) -> None:
    if len(set(team.members)) != len(team.members):
        raise TeamInvalid("Invalid team: repeated member.")
    profiles = get_catalog().profiles
    for member in team.members:
        if member not in profiles:
            raise TeamInvalid(f"Invalid team: unknown agent '{member}'.")


def list_teams() -> TeamList:
    """Return valid teams, and an issue for each file that cannot be used."""
    if not TEAMS_DIR.is_dir() or TEAMS_DIR.is_symlink():
        return TeamList(teams=[], issues=[])
    teams, issues = [], []
    for path in sorted(TEAMS_DIR.glob("*.yaml")):
        try:
            teams.append(_read_team(path))
        except TeamFileError as exc:
            issues.append(TeamIssue(file=path.name, error=str(exc)))
    return TeamList(teams=teams, issues=issues)


def get_team(team_id: str) -> Team:
    path = _team_path(team_id)
    if not path.is_file():
        raise TeamNotFound(team_id)
    return _read_team(path)


def _dump(team: Team) -> str:
    return yaml.safe_dump(
        team.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )


def create_team(team: Team) -> Team:
    _validate(team)
    path = _team_path(team.id, create_folder=True)
    with _lock:
        try:
            write_config_file(path, _dump(team), exclusive=True)
        except FileExistsError as exc:
            raise TeamExists(team.id) from exc
    return team


def update_team(team_id: str, team: Team) -> Team:
    if team.id != team_id:
        raise TeamInvalid("The team id cannot change.")
    _validate(team)
    with _lock:
        path = _team_path(team_id)
        if not path.is_file():
            raise TeamNotFound(team_id)
        if path.is_symlink():
            raise TeamFileError(f"{path.name}: must not be a symbolic link.")
        write_config_file(path, _dump(team), exclusive=False)
    return team
