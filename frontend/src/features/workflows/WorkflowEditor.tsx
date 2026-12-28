import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, Copy, Play, Plus, Save, Trash2 } from 'lucide-react'
import { type ComponentProps, type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { useFollowRun } from '@/features/control/useFollowRun'
import {
  addNode,
  connect,
  moveNode,
  nodeStatuses,
  removeEdge,
  removeNode,
} from '@/features/workflows/graph'
import { WorkflowCanvas } from '@/features/workflows/WorkflowCanvas'
import {
  type AgentProfile,
  createWorkflowDefinition,
  duplicateWorkflowDefinition,
  startCopyReviewRun,
  startGraphRun,
  updateWorkflowDefinition,
  validateWorkflow,
  type WorkflowGraph,
} from '@/lib/api'

const SELECT_CLASS = 'h-9 rounded-md border bg-transparent px-3 text-sm'

type CanvasProps = Omit<ComponentProps<typeof WorkflowCanvas>, 'statuses'>

/** The canvas colored by a run's live events. Remount with a new key per run. */
function LiveCanvas({
  runId,
  workflowId,
  ...canvas
}: CanvasProps & {
  runId: string
  workflowId: string
}) {
  const run = useFollowRun(runId, workflowId)
  return (
    <div className="flex flex-col gap-2">
      <WorkflowCanvas {...canvas} statuses={nodeStatuses(run.events)} />
      <p role="status" className="text-sm">
        {run.error
          ? `Could not follow the run: ${run.error}`
          : run.outcome === null
            ? 'Running…'
            : run.outcome.kind === 'finished'
              ? `Run ${run.outcome.run.status}.`
              : run.outcome.message}
      </p>
    </div>
  )
}

type WorkflowEditorProps = {
  workflow: WorkflowGraph
  isNew: boolean
  builtin: boolean
  agents: AgentProfile[]
  onSaved: (graph: WorkflowGraph, notice: string) => void
}

export function WorkflowEditor({ workflow, isNew, builtin, agents, onSaved }: WorkflowEditorProps) {
  const [graph, setGraph] = useState(workflow)
  const [agent, setAgent] = useState(agents[0]?.id ?? '')
  const [source, setSource] = useState('')
  const [target, setTarget] = useState('')
  const [copyId, setCopyId] = useState('')
  const [brief, setBrief] = useState('')
  const [runId, setRunId] = useState<string | null>(null)
  const [errors, setErrors] = useState<string[] | null>(null)
  const agentNames = Object.fromEntries(agents.map((profile) => [profile.id, profile.name]))
  const activeAgents = agents.filter((profile) => profile.status === 'active')
  const nodeIds = graph.nodes.map((node) => node.id)
  const dirty = JSON.stringify(graph) !== JSON.stringify(workflow)

  const validate = useMutation({
    mutationFn: () => validateWorkflow(graph),
    onSuccess: (result) => setErrors(result.errors),
  })
  const save = useMutation({
    mutationFn: () => (isNew ? createWorkflowDefinition(graph) : updateWorkflowDefinition(graph)),
    onSuccess: (saved) => onSaved(saved, `Saved version ${saved.version}.`),
  })
  const duplicate = useMutation({
    mutationFn: () => duplicateWorkflowDefinition(workflow.id, { id: copyId.trim() }),
    onSuccess: (copy) => onSaved(copy, `Duplicated as ${copy.id}.`),
  })
  const run = useMutation({
    mutationFn: () => (builtin ? startCopyReviewRun(brief) : startGraphRun(workflow.id, brief)),
    onSuccess: (accepted) => setRunId(accepted.run_id),
  })

  /**
   * Apply one change to the latest graph. React Flow reports a multi-element
   * deletion as several calls in one event, so each must build on the last.
   */
  function edit(change: (current: WorkflowGraph) => WorkflowGraph) {
    setGraph(change)
    setErrors(null)
  }

  function submitConnection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    edit((current) => connect(current, source, target))
  }

  const canvas: CanvasProps = {
    graph,
    agentNames,
    readOnly: builtin,
    onConnect: (from, to) => edit((current) => connect(current, from, to)),
    onMove: (nodeId, position) => setGraph((current) => moveNode(current, nodeId, position)),
    onRemoveNode: (nodeId) => edit((current) => removeNode(current, nodeId)),
    onRemoveEdge: (from, to) => edit((current) => removeEdge(current, from, to)),
  }
  const canRun = !isNew && !dirty && (!builtin || workflow.id === 'copy-review')

  return (
    <div className="flex flex-col gap-4">
      {builtin && (
        <p className="text-sm text-muted-foreground">
          Built-in workflow, defined in code. Duplicate it to edit a copy.
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="workflow-id" className="text-sm font-medium">
            Workflow id
          </label>
          <Input
            id="workflow-id"
            value={graph.id}
            disabled={!isNew}
            onChange={(event) => {
              const value = event.target.value
              edit((current) => ({ ...current, id: value }))
            }}
            placeholder="lowercase-with-dashes"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="workflow-name" className="text-sm font-medium">
            Workflow name
          </label>
          <Input
            id="workflow-name"
            value={graph.name}
            disabled={builtin}
            onChange={(event) => {
              const value = event.target.value
              edit((current) => ({ ...current, name: value }))
            }}
          />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <label htmlFor="workflow-description" className="text-sm font-medium">
            Workflow description
          </label>
          <Input
            id="workflow-description"
            value={graph.description}
            disabled={builtin}
            onChange={(event) => {
              const value = event.target.value
              edit((current) => ({ ...current, description: value }))
            }}
          />
        </div>
      </div>
      {runId ? (
        <LiveCanvas key={runId} runId={runId} workflowId={workflow.id} {...canvas} />
      ) : (
        <WorkflowCanvas {...canvas} statuses={{}} />
      )}
      {!builtin && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            <label htmlFor="palette-agent" className="text-sm font-medium">
              Agent to add
            </label>
            <div className="flex gap-2">
              <select
                id="palette-agent"
                className={SELECT_CLASS}
                value={agent}
                onChange={(event) => setAgent(event.target.value)}
              >
                {activeAgents.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.name}
                  </option>
                ))}
              </select>
              <Button
                type="button"
                variant="outline"
                disabled={agent === ''}
                onClick={() => edit((current) => addNode(current, agent))}
              >
                <Plus aria-hidden />
                Add node
              </Button>
            </div>
            <ul aria-label="Nodes" className="flex flex-col gap-1 text-sm">
              {graph.nodes.map((node) => (
                <li key={node.id} className="flex items-center justify-between gap-2">
                  <span>
                    <code>{node.id}</code> · {agentNames[node.agent] ?? node.agent}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={`Remove node ${node.id}`}
                    onClick={() => edit((current) => removeNode(current, node.id))}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                </li>
              ))}
            </ul>
          </div>
          <form
            aria-label="Connect nodes"
            onSubmit={submitConnection}
            className="flex flex-col gap-2"
          >
            <span className="text-sm font-medium">Dependencies</span>
            <div className="flex flex-wrap gap-2">
              <label htmlFor="edge-source" className="sr-only">
                From node
              </label>
              <select
                id="edge-source"
                className={SELECT_CLASS}
                value={source}
                onChange={(event) => setSource(event.target.value)}
              >
                <option value="">From…</option>
                {nodeIds.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
              <label htmlFor="edge-target" className="sr-only">
                To node
              </label>
              <select
                id="edge-target"
                className={SELECT_CLASS}
                value={target}
                onChange={(event) => setTarget(event.target.value)}
              >
                <option value="">To…</option>
                {nodeIds.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
              <Button type="submit" variant="outline" disabled={!source || !target}>
                Connect
              </Button>
            </div>
            <ul aria-label="Edges" className="flex flex-col gap-1 text-sm">
              {graph.edges.map((edge) => (
                <li
                  key={`${edge.source}->${edge.target}`}
                  className="flex items-center justify-between gap-2"
                >
                  <span>
                    <code>{edge.source}</code> → <code>{edge.target}</code>
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={`Remove edge ${edge.source} to ${edge.target}`}
                    onClick={() => edit((current) => removeEdge(current, edge.source, edge.target))}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                </li>
              ))}
            </ul>
          </form>
        </div>
      )}
      {errors !== null && (
        <div role="alert" aria-label="Validation" className="text-sm">
          {errors.length === 0 ? (
            <p>The workflow is valid.</p>
          ) : (
            <ul className="list-disc pl-5 text-destructive">
              {errors.map((error) => (
                <li key={error}>{error}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {[validate.error, save.error, duplicate.error, run.error].map(
        (error) =>
          error && (
            <p key={error.message} role="alert" className="text-sm text-destructive">
              {error.message}
            </p>
          ),
      )}
      {!builtin && (
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={() => validate.mutate()}>
            <CheckCircle2 aria-hidden />
            Validate
          </Button>
          <Button type="button" disabled={save.isPending} onClick={() => save.mutate()}>
            <Save aria-hidden />
            {isNew ? 'Create workflow' : 'Save workflow'}
          </Button>
        </div>
      )}
      {!isNew && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            <label htmlFor="run-brief" className="text-sm font-medium">
              Brief
            </label>
            <Textarea
              id="run-brief"
              value={brief}
              onChange={(event) => setBrief(event.target.value)}
              disabled={!canRun}
            />
            {workflow.id === 'create-reel' && (
              <p className="text-xs text-muted-foreground">Run reels from the Creative page.</p>
            )}
            {dirty && !builtin && (
              <p className="text-xs text-muted-foreground">Save the workflow to run it.</p>
            )}
            <Button
              type="button"
              className="self-start"
              disabled={!canRun || brief.trim() === '' || run.isPending}
              onClick={() => run.mutate()}
            >
              <Play aria-hidden />
              Run
            </Button>
          </div>
          <div className="flex flex-col gap-2">
            <label htmlFor="copy-id" className="text-sm font-medium">
              New workflow id
            </label>
            <div className="flex gap-2">
              <Input
                id="copy-id"
                value={copyId}
                onChange={(event) => setCopyId(event.target.value)}
                placeholder="lowercase-with-dashes"
              />
              <Button
                type="button"
                variant="outline"
                disabled={copyId.trim() === '' || duplicate.isPending}
                onClick={() => duplicate.mutate()}
              >
                <Copy aria-hidden />
                Duplicate
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">Version {workflow.version}</p>
          </div>
        </div>
      )}
    </div>
  )
}
