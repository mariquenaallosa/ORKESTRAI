"""Workflow graphs built in the editor, stored as versioned YAML files."""

import re
import threading
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.agent_admin import archive_version, write_config_file
from app.catalog import get_catalog
from app.orchestrator.plan import PlanError, TaskSpec, WorkflowDefinition
from app.orchestrator.scheduler import topological_order
from app.profiles import AgentId, NonEmpty, validation_message
from app.reel import CREATE_REEL
from app.skills import SKILL_NAME_PATTERN
from app.workflow import COPY_REVIEW

WORKFLOWS_DIR = Path(__file__).resolve().parents[1] / "config" / "workflows"
HISTORY_DIR = "history"
MAX_NODES = 50
# Run-level events use this step name, so no node may take it.
RUN_STEP = "workflow"
# Built-in workflows keep their own endpoints, so their ids are reserved.
RESERVED_IDS = frozenset({COPY_REVIEW.id, CREATE_REEL.id, "validate", HISTORY_DIR})
_lock = threading.Lock()

Coordinate = Annotated[float, Field(ge=-100_000, le=100_000)]


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    x: Coordinate = 0
    y: Coordinate = 0


class WorkflowNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: AgentId
    type: Literal["agent"] = "agent"
    agent: AgentId
    position: Position = Position()


class WorkflowEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: AgentId
    target: AgentId


class WorkflowGraph(BaseModel):
    """A workflow as the editor saves it. ``version`` is the version edited."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: AgentId
    name: NonEmpty
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    # The size limit is checked by validation, so it shows as a graph error.
    nodes: Annotated[tuple[WorkflowNode, ...], Field(max_length=500)] = ()
    edges: Annotated[tuple[WorkflowEdge, ...], Field(max_length=2000)] = ()
    version: Annotated[int, Field(ge=1)] = 1


class WorkflowSummary(BaseModel):
    id: str
    name: str
    description: str
    version: int
    builtin: bool


class WorkflowIssue(BaseModel):
    file: str
    error: str


class WorkflowList(BaseModel):
    workflows: list[WorkflowSummary]
    issues: list[WorkflowIssue]


class Validation(BaseModel):
    valid: bool
    errors: list[str]


class DuplicateWorkflow(BaseModel):
    id: AgentId
    name: str | None = None


class WorkflowNotFound(LookupError):
    pass


class WorkflowExists(Exception):
    pass


class WorkflowInvalid(ValueError):
    pass


class WorkflowConflict(Exception):
    pass


class WorkflowFileError(ValueError):
    pass


def to_definition(graph: WorkflowGraph) -> WorkflowDefinition:
    """Turn a graph into engine tasks; each edge makes its target depend on its source."""
    tasks = []
    for node in graph.nodes:
        sources = [edge.source for edge in graph.edges if edge.target == node.id]
        tasks.append(
            TaskSpec(
                id=node.id, agent=node.agent, depends_on=tuple(dict.fromkeys(sources))
            )
        )
    return WorkflowDefinition(id=graph.id, tasks=tuple(tasks))


def validation_errors(graph: WorkflowGraph) -> list[str]:
    """Return every reason the graph cannot run, in a stable order."""
    errors: list[str] = []
    if graph.id in RESERVED_IDS:
        errors.append(f"The workflow id '{graph.id}' is reserved.")
    if not graph.nodes:
        errors.append("The workflow has no nodes.")
    if len(graph.nodes) > MAX_NODES:
        errors.append(f"The workflow has more than {MAX_NODES} nodes.")
    node_ids = [node.id for node in graph.nodes]
    if RUN_STEP in node_ids:
        errors.append(f"Node id '{RUN_STEP}' is reserved.")
    for node_id in sorted({i for i in node_ids if node_ids.count(i) > 1}):
        errors.append(f"Node id '{node_id}' is repeated.")
    profiles = get_catalog().profiles
    for node in graph.nodes:
        profile = profiles.get(node.agent)
        if profile is None:
            errors.append(f"Node '{node.id}' uses unknown agent '{node.agent}'.")
        elif profile.status != "active":
            errors.append(f"Node '{node.id}' uses disabled agent '{node.agent}'.")
    known = set(node_ids)
    edge_keys = [(edge.source, edge.target) for edge in graph.edges]
    for source, target in edge_keys:
        for end in (source, target):
            if end not in known:
                errors.append(f"Edge {source} -> {target} uses missing node '{end}'.")
    for source, target in sorted({k for k in edge_keys if edge_keys.count(k) > 1}):
        errors.append(f"Edge {source} -> {target} is repeated.")
    if not errors:
        try:
            topological_order(to_definition(graph).tasks)
        except PlanError:
            errors.append("The workflow has a dependency cycle.")
    return errors


def validate(graph: WorkflowGraph) -> Validation:
    errors = validation_errors(graph)
    return Validation(valid=not errors, errors=errors)


def _require_valid(graph: WorkflowGraph) -> None:
    errors = validation_errors(graph)
    if errors:
        raise WorkflowInvalid("Invalid workflow: " + " ".join(errors))


def _folder(*, create: bool = False) -> Path:
    if WORKFLOWS_DIR.is_symlink():
        raise WorkflowFileError("The workflows folder must not be a symbolic link.")
    if create:
        WORKFLOWS_DIR.mkdir(exist_ok=True)
    return WORKFLOWS_DIR.resolve()


def _path(workflow_id: str, *, create_folder: bool = False) -> Path:
    if workflow_id in RESERVED_IDS and create_folder:
        raise WorkflowInvalid(
            f"Invalid workflow: The workflow id '{workflow_id}' is reserved."
        )
    if (
        not re.fullmatch(SKILL_NAME_PATTERN, workflow_id)
        or len(workflow_id) > 40
        or workflow_id in RESERVED_IDS
    ):
        raise WorkflowNotFound(workflow_id)
    return _folder(create=create_folder) / f"{workflow_id}.yaml"


def _history(workflow_id: str) -> Path:
    folder = _folder() / HISTORY_DIR
    for part in (folder, folder / workflow_id):
        if part.is_symlink():
            raise WorkflowFileError("The history folder must not be a symbolic link.")
        part.mkdir(exist_ok=True)
    return folder / workflow_id


def _read(path: Path) -> WorkflowGraph:
    if path.is_symlink():
        raise WorkflowFileError(f"{path.name}: must not be a symbolic link.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        graph = WorkflowGraph.model_validate(data)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise WorkflowFileError(f"{path.name}: could not read the workflow.") from exc
    except ValidationError as exc:
        raise WorkflowFileError(f"{path.name}: {validation_message(exc)}") from exc
    return graph


def _dump(graph: WorkflowGraph) -> str:
    return yaml.safe_dump(
        graph.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )


def get_workflow(workflow_id: str) -> WorkflowGraph:
    path = _path(workflow_id)
    if not path.is_file():
        raise WorkflowNotFound(workflow_id)
    graph = _read(path)
    if graph.id != workflow_id:
        raise WorkflowFileError(f"{path.name}: id '{graph.id}' must match the file.")
    return graph


def list_workflows() -> WorkflowList:
    """List built-in workflows first, then saved ones, reporting unusable files."""
    summaries = [
        WorkflowSummary(
            id=graph.id,
            name=graph.name,
            description=graph.description,
            version=graph.version,
            builtin=True,
        )
        for graph in builtin_graphs().values()
    ]
    issues: list[WorkflowIssue] = []
    if WORKFLOWS_DIR.is_dir() and not WORKFLOWS_DIR.is_symlink():
        for path in sorted(WORKFLOWS_DIR.glob("*.yaml")):
            try:
                graph = get_workflow(path.stem)
            except (WorkflowFileError, WorkflowNotFound) as exc:
                message = (
                    str(exc)
                    if isinstance(exc, WorkflowFileError)
                    else (f"{path.name}: the file name is not a valid workflow id.")
                )
                issues.append(WorkflowIssue(file=path.name, error=message))
                continue
            summaries.append(
                WorkflowSummary(
                    id=graph.id,
                    name=graph.name,
                    description=graph.description,
                    version=graph.version,
                    builtin=False,
                )
            )
    return WorkflowList(workflows=summaries, issues=issues)


def create_workflow(graph: WorkflowGraph) -> WorkflowGraph:
    path = _path(graph.id, create_folder=True)
    created = graph.model_copy(update={"version": 1})
    _require_valid(created)
    with _lock:
        try:
            write_config_file(path, _dump(created), exclusive=True)
        except FileExistsError as exc:
            raise WorkflowExists(graph.id) from exc
    return created


def update_workflow(workflow_id: str, graph: WorkflowGraph) -> WorkflowGraph:
    if graph.id != workflow_id:
        raise WorkflowInvalid("The workflow id cannot change.")
    _require_valid(graph)
    with _lock:
        current = get_workflow(workflow_id)
        if graph.version != current.version:
            raise WorkflowConflict(
                "The workflow changed since it was loaded. Reload it."
            )
        path = _path(workflow_id)
        archive_version(_history(workflow_id), current.version, path)
        saved = graph.model_copy(update={"version": current.version + 1})
        write_config_file(path, _dump(saved), exclusive=False)
    return saved


def duplicate_workflow(workflow_id: str, request: DuplicateWorkflow) -> WorkflowGraph:
    source = builtin_graphs().get(workflow_id) or get_workflow(workflow_id)
    name = (request.name or "").strip() or f"{source.name} (copy)"
    return create_workflow(source.model_copy(update={"id": request.id, "name": name}))


def list_versions(workflow_id: str) -> list[WorkflowGraph]:
    get_workflow(workflow_id)
    folder = _folder() / HISTORY_DIR / workflow_id
    if folder.is_symlink() or not folder.is_dir():
        return []
    versions = [
        _read(path)
        for path in folder.glob("v*.yaml")
        if re.fullmatch(r"v[1-9][0-9]*\.yaml", path.name)
    ]
    return sorted(versions, key=lambda version: version.version)


# --- built-in workflows -------------------------------------------------------

BUILTIN_DESCRIPTIONS = {
    COPY_REVIEW.id: (
        "Copy and review",
        "The copywriter drafts and the reviewer reviews.",
    ),
    CREATE_REEL.id: ("Create reel", "Render a client reel and verify its format."),
}


def builtin_graphs() -> dict[str, WorkflowGraph]:
    """Show the code-defined workflows as graphs; they are read-only."""
    graphs = {}
    for definition in (COPY_REVIEW, CREATE_REEL):
        name, description = BUILTIN_DESCRIPTIONS[definition.id]
        graphs[definition.id] = WorkflowGraph(
            id=definition.id,
            name=name,
            description=description,
            nodes=tuple(
                WorkflowNode(
                    id=task.id, agent=task.agent, position=Position(x=0, y=index * 120)
                )
                for index, task in enumerate(definition.tasks)
            ),
            edges=tuple(
                WorkflowEdge(source=dependency, target=task.id)
                for task in definition.tasks
                for dependency in task.depends_on
            ),
            version=1,
        )
    return graphs
