import '@xyflow/react/dist/style.css'

import {
  Background,
  type Connection,
  Controls,
  type Edge,
  type EdgeChangeset,
  MarkerType,
  type Node,
  type NodeChangeset,
  ReactFlow,
} from '@xyflow/react'
import { useState } from 'react'

import { edgeId, type NodeStatus } from '@/features/workflows/graph'
import type { WorkflowGraph } from '@/lib/api'

const STATUS_COLORS: Record<NodeStatus, string> = {
  pending: '#94A3B8',
  running: '#61DAFB',
  completed: '#22C55E',
  failed: '#EF4444',
  skipped: '#64748B',
  cancelled: '#F59E0B',
}

type WorkflowCanvasProps = {
  graph: WorkflowGraph
  agentNames: Record<string, string>
  statuses: Record<string, NodeStatus>
  readOnly: boolean
  onConnect: (source: string, target: string) => void
  onMove: (nodeId: string, position: { x: number; y: number }) => void
  onRemoveNode: (nodeId: string) => void
  onRemoveEdge: (source: string, target: string) => void
}

/**
 * Draws the graph with React Flow. The editor owns the graph; React Flow's
 * own node state only keeps what it measures, drags, and selects.
 */
export function WorkflowCanvas({
  graph,
  agentNames,
  statuses,
  readOnly,
  onConnect,
  onMove,
  onRemoveNode,
  onRemoveEdge,
}: WorkflowCanvasProps) {
  // React Flow's own view of each element: measured size, drag, selection.
  const [flowNodes, setFlowNodes] = useState<Node[]>([])
  const [flowEdges, setFlowEdges] = useState<Edge[]>([])

  const nodes: Node[] = graph.nodes.map((node) => {
    const flow = flowNodes.find((candidate) => candidate.id === node.id)
    const status = statuses[node.id]
    const agent = agentNames[node.agent] ?? node.agent
    return {
      ...flow,
      id: node.id,
      // While dragging, React Flow's position leads; afterwards the graph's.
      position: flow?.dragging ? flow.position : node.position,
      data: { label: `${node.id} · ${agent}${status ? ` · ${status}` : ''}` },
      style: { border: `2px solid ${STATUS_COLORS[status ?? 'pending']}` },
    }
  })
  const edges: Edge[] = graph.edges.map((edge) => {
    const id = edgeId(edge.source, edge.target)
    return {
      ...flowEdges.find((candidate) => candidate.id === id),
      id,
      source: edge.source,
      target: edge.target,
      markerEnd: { type: MarkerType.ArrowClosed },
    }
  })

  function changeNodes(changes: NodeChangeset<Node>) {
    setFlowNodes(changes.applyTo(nodes))
    for (const change of changes) {
      // Save the position once a drag ends.
      if (change.type === 'position' && change.position && !change.dragging) {
        onMove(change.id, change.position)
      }
    }
  }

  function changeEdges(changes: EdgeChangeset<Edge>) {
    setFlowEdges(changes.applyTo(edges))
  }

  return (
    <div className="h-[28rem] rounded-md border" aria-label="Workflow canvas">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={changeNodes}
        onEdgesChange={changeEdges}
        onConnect={(connection: Connection) => onConnect(connection.source, connection.target)}
        onNodesDelete={(deleted) => deleted.forEach((node) => onRemoveNode(node.id))}
        onEdgesDelete={(deleted) =>
          deleted.forEach((edge) => onRemoveEdge(edge.source, edge.target))
        }
        nodesDraggable={!readOnly}
        nodesConnectable={!readOnly}
        elementsSelectable={!readOnly}
        deleteKeyCode={readOnly ? null : ['Backspace', 'Delete']}
        fitView
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  )
}
