from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.profiles import AgentProfile, load_profiles
from app.skills import SkillRegistry, load_skills
from app.tools import TOOLS

# Every permission some tool requires; profiles may only set these.
PERMISSION_NAMES = frozenset(
    permission for tool in TOOLS.values() for permission in tool.permissions
)

SKILLS_DIR = Path(__file__).resolve().parents[2] / "skills"
PROFILES_DIR = Path(__file__).resolve().parents[1] / "config" / "agents"


@dataclass(frozen=True)
class Catalog:
    skills: SkillRegistry
    profiles: dict[str, AgentProfile]


def load_catalog(skills_dir: Path, profiles_dir: Path) -> Catalog:
    skills = load_skills(skills_dir)
    return Catalog(
        skills=skills,
        profiles=load_profiles(profiles_dir, skills, set(TOOLS), set(PERMISSION_NAMES)),
    )


@cache
def _cached_catalog(skills_dir: Path, profiles_dir: Path) -> Catalog:
    return load_catalog(skills_dir, profiles_dir)


def get_catalog() -> Catalog:
    """Return the catalog for the configured directories, loaded once."""
    return _cached_catalog(SKILLS_DIR, PROFILES_DIR)


def clear_catalog() -> None:
    _cached_catalog.cache_clear()
