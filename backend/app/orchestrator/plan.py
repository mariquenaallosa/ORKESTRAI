from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

TaskStatus = Literal["completed", "failed", "skipped", "cancelled"]


class PlanError(ValueError):
    """A workflow definition cannot be turned into an executable plan."""


class TaskError(Exception):
    """A task handler failed in an expected way, such as a provider error."""


class TaskSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    agent: str
    depends_on: tuple[str, ...] = ()


class WorkflowDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    tasks: tuple[TaskSpec, ...]


class Plan(BaseModel):
    """A validated workflow whose tasks are ordered after their dependencies."""

    model_config = ConfigDict(frozen=True)

    workflow_id: str
    tasks: tuple[TaskSpec, ...]


@dataclass(frozen=True)
class TaskContext:
    input: str
    outputs: Mapping[str, str]
    # Lets one agent's handler tell its tasks apart.
    task_id: str = ""


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    status: TaskStatus
    output: str | None = None
