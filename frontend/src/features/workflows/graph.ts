import type { WorkflowGraph, WorkflowStepEvent } from '@/lib/api'

export type NodeStatus = 'pending' | 'running' | 'completed' | 'failed' | 'skipped' | 'cancelled'

export const NEW_WORKFLOW: WorkflowGraph = {
  id: '',
  name: '',
  description: '',
  nodes: [],
  edges: [],
  version: 1,
}

/** Add an agent node with an id not used yet, below the existing nodes. */
export function addNode(graph: WorkflowGraph, agent: string): WorkflowGraph {
  const ids = new Set(graph.nodes.map((node) => node.id))
  let index = 1
  while (ids.has(`${agent}-${index}`)) {
    index += 1
  }
  const lowest = Math.max(-120, ...graph.nodes.map((node) => node.position.y))
  return {
    ...graph,
    nodes: [
      ...graph.nodes,
      {
        id: `${agent}-${index}`,
        type: 'agent',
        agent,
        position: { x: 0, y: lowest + 120 },
      },
    ],
  }
}

/** Make `target` depend on `source`; repeated edges and self-loops are ignored. */
export function connect(graph: WorkflowGraph, source: string, target: string): WorkflowGraph {
  if (
    source === target ||
    graph.edges.some((edge) => edge.source === source && edge.target === target)
  ) {
    return graph
  }
  return { ...graph, edges: [...graph.edges, { source, target }] }
}

export function removeNode(graph: WorkflowGraph, nodeId: string): WorkflowGraph {
  return {
    ...graph,
    nodes: graph.nodes.filter((node) => node.id !== nodeId),
    edges: graph.edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
  }
}

export function removeEdge(graph: WorkflowGraph, source: string, target: string): WorkflowGraph {
  return {
    ...graph,
    edges: graph.edges.filter((edge) => edge.source !== source || edge.target !== target),
  }
}

export function moveNode(
  graph: WorkflowGraph,
  nodeId: string,
  position: { x: number; y: number },
): WorkflowGraph {
  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      node.id === nodeId
        ? { ...node, position: { x: Math.round(position.x), y: Math.round(position.y) } }
        : node,
    ),
  }
}

export function edgeId(source: string, target: string): string {
  return `${source}->${target}`
}

/** The latest status of each node, from a run's events in order. */
export function nodeStatuses(events: WorkflowStepEvent[]): Record<string, NodeStatus> {
  const statuses: Record<string, NodeStatus> = {}
  for (const event of events) {
    if (event.step === 'workflow') {
      continue
    }
    if (event.status === 'started') {
      statuses[event.step] = 'running'
    } else if (
      event.status === 'completed' ||
      event.status === 'failed' ||
      event.status === 'skipped' ||
      event.status === 'cancelled'
    ) {
      statuses[event.step] = event.status
    }
  }
  return statuses
}
