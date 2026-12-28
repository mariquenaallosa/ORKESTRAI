"""Create, edit, duplicate and version agent profiles stored as YAML files."""

import os
import re
import tempfile
import threading
from pathlib import Path

import yaml
from pydantic import BaseModel

from app import catalog
from app.profiles import (
    AgentId,
    AgentProfile,
    ProfileError,
    assignment_errors,
    read_profile,
)
from app.reel import CREATE_REEL
from app.skills import SKILL_NAME_PATTERN
from app.tools import TOOLS
from app.workflow import COPY_REVIEW

HISTORY_DIR = "history"
CONFIG_FILE_MODE = 0o644
WORKFLOWS = (COPY_REVIEW, CREATE_REEL)
# Saves read the current version, archive it and write the next one, so
# they run one at a time.
_lock = threading.Lock()


class AgentNotFound(LookupError):
    pass


class AgentExists(Exception):
    pass


class AgentInvalid(ValueError):
    pass


class AgentConflict(Exception):
    pass


class DuplicateRequest(BaseModel):
    id: AgentId
    name: str | None = None


def workflow_agents() -> dict[str, list[str]]:
    """Map each workflow to the agents its tasks need."""
    return {
        workflow.id: sorted({task.agent for task in workflow.tasks})
        for workflow in WORKFLOWS
    }


def agents_in_use() -> set[str]:
    return {agent for agents in workflow_agents().values() for agent in agents}


def _root() -> Path:
    root = catalog.PROFILES_DIR
    if root.is_symlink() or not root.is_dir():
        raise ProfileError("The agent profiles folder is not available.")
    return root.resolve()


def _profile_path(agent_id: str) -> Path:
    """Return the profile file for an ID, refusing IDs that could leave the folder."""
    if not re.fullmatch(SKILL_NAME_PATTERN, agent_id) or len(agent_id) > 40:
        raise AgentNotFound(agent_id)
    return _root() / f"{agent_id}.yaml"


def _history_dir(agent_id: str) -> Path:
    folder = _root() / HISTORY_DIR
    for part in (folder, folder / agent_id):
        if part.is_symlink():
            raise ProfileError("The agent history folder must not be a symbolic link.")
        part.mkdir(exist_ok=True)
    return folder / agent_id


def _dump(profile: AgentProfile) -> str:
    return yaml.safe_dump(
        profile.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )


def write_config_file(path: Path, text: str, *, exclusive: bool) -> None:
    # mkstemp creates a new file exclusively, so it never follows a symlink
    # left in the folder. An exclusive write links the finished file into
    # place, which fails when the target already exists.
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        # mkstemp makes the file private; config files are readable like the
        # tracked ones.
        os.fchmod(handle, CONFIG_FILE_MODE)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        if exclusive:
            os.link(temporary, path)
        else:
            if path.is_symlink():
                raise ProfileError(f"{path.name}: must not be a symbolic link.")
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def archive_version(history: Path, version: int, current: Path) -> None:
    """Copy the current file to ``history/v<version>.yaml`` without replacing."""
    archive = history / f"v{version}.yaml"
    text = current.read_text(encoding="utf-8")
    try:
        write_config_file(archive, text, exclusive=True)
    except FileExistsError as exc:
        # A save that failed after archiving left this exact copy, so it can
        # be kept. Any other archived text is never replaced.
        if archive.is_symlink() or archive.read_text(encoding="utf-8") != text:
            raise ProfileError(f"Version {version} is already archived.") from exc


def _validate(profile: AgentProfile) -> None:
    current = catalog.get_catalog()
    errors = assignment_errors(
        profile, current.skills, set(TOOLS), set(catalog.PERMISSION_NAMES)
    )
    if errors:
        raise AgentInvalid(f"Invalid agent: {errors[0]}.")


def get_agent(agent_id: str) -> AgentProfile:
    path = _profile_path(agent_id)
    if not path.is_file():
        raise AgentNotFound(agent_id)
    return read_profile(path)


def create_agent(profile: AgentProfile) -> AgentProfile:
    path = _profile_path(profile.id)
    created = profile.model_copy(update={"version": 1})
    _validate(created)
    with _lock:
        try:
            write_config_file(path, _dump(created), exclusive=True)
        except FileExistsError as exc:
            raise AgentExists(profile.id) from exc
        catalog.clear_catalog()
    return created


def update_agent(agent_id: str, profile: AgentProfile) -> AgentProfile:
    """Save a new version; ``profile.version`` must be the version being edited."""
    if profile.id != agent_id:
        raise AgentInvalid("The agent id cannot change.")
    if profile.status == "disabled" and agent_id in agents_in_use():
        raise AgentConflict("This agent is used by a workflow and cannot be disabled.")
    _validate(profile)
    with _lock:
        current = get_agent(agent_id)
        if profile.version != current.version:
            raise AgentConflict("The agent changed since it was loaded. Reload it.")
        path = _profile_path(agent_id)
        archive_version(_history_dir(agent_id), current.version, path)
        saved = profile.model_copy(update={"version": current.version + 1})
        write_config_file(path, _dump(saved), exclusive=False)
        catalog.clear_catalog()
    return saved


def duplicate_agent(agent_id: str, request: DuplicateRequest) -> AgentProfile:
    source = get_agent(agent_id)
    name = (request.name or "").strip() or f"{source.name} (copy)"
    return create_agent(source.model_copy(update={"id": request.id, "name": name}))


def list_versions(agent_id: str) -> list[AgentProfile]:
    """Return the archived versions of an agent, oldest first."""
    get_agent(agent_id)
    folder = _root() / HISTORY_DIR / agent_id
    if folder.is_symlink() or not folder.is_dir():
        return []
    versions = []
    for path in folder.glob("v*.yaml"):
        if re.fullmatch(r"v[1-9][0-9]*\.yaml", path.name):
            versions.append(read_profile(path))
    return sorted(versions, key=lambda version: version.version)
