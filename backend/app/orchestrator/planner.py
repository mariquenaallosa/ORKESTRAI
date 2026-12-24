from collections.abc import Collection

from app.orchestrator.plan import Plan, PlanError, WorkflowDefinition
from app.orchestrator.scheduler import topological_order


def build_plan(definition: WorkflowDefinition, agents: Collection[str]) -> Plan:
    """Validate a workflow definition and order its tasks deterministically."""
    task_ids: set[str] = set()
    for task in definition.tasks:
        if task.id in task_ids:
            raise PlanError(f"Duplicate task id: {task.id}")
        task_ids.add(task.id)

    for task in definition.tasks:
        for dependency in task.depends_on:
            if dependency not in task_ids:
                raise PlanError(f"Task {task.id} depends on unknown task {dependency}")
        if task.agent not in agents:
            raise PlanError(f"Task {task.id} uses unregistered agent {task.agent}")

    return Plan(workflow_id=definition.id, tasks=topological_order(definition.tasks))
