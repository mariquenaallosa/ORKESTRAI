import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { NEW_WORKFLOW } from '@/features/workflows/graph'
import { WorkflowEditor } from '@/features/workflows/WorkflowEditor'
import {
  type AgentProfile,
  getWorkflowDefinition,
  listAgentProfiles,
  listWorkflowDefinitions,
  type WorkflowGraph,
} from '@/lib/api'

// Not a valid workflow id, so it never collides with a real workflow.
const NEW = ':new'

function WorkflowDetail({
  workflowId,
  builtin,
  agents,
  onSaved,
}: {
  workflowId: string
  builtin: boolean
  agents: AgentProfile[]
  onSaved: (graph: WorkflowGraph, notice: string) => void
}) {
  const workflow = useQuery({
    queryKey: ['workflow-definition', workflowId],
    queryFn: () => getWorkflowDefinition(workflowId),
  })
  if (workflow.isPending) {
    return <p className="text-sm text-muted-foreground">Loading…</p>
  }
  if (workflow.error) {
    return <p className="text-sm text-destructive">{workflow.error.message}</p>
  }
  return (
    <WorkflowEditor
      key={`${workflowId}:${workflow.data.version}`}
      workflow={workflow.data}
      isNew={false}
      builtin={builtin}
      agents={agents}
      onSaved={onSaved}
    />
  )
}

export function WorkflowsPage() {
  const queryClient = useQueryClient()
  const workflows = useQuery({
    queryKey: ['workflow-definitions'],
    queryFn: listWorkflowDefinitions,
  })
  const agents = useQuery({ queryKey: ['agent-profiles'], queryFn: listAgentProfiles })
  const [chosen, setChosen] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const selected = chosen ?? workflows.data?.workflows[0]?.id ?? null
  const summary = workflows.data?.workflows.find((workflow) => workflow.id === selected)

  function choose(workflowId: string) {
    setChosen(workflowId)
    setNotice(null)
  }

  function saved(graph: WorkflowGraph, message: string) {
    queryClient.setQueryData(['workflow-definition', graph.id], graph)
    void queryClient.invalidateQueries({ queryKey: ['workflow-definitions'] })
    setChosen(graph.id)
    setNotice(message)
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Workflows</h1>
      {workflows.isPending && <p className="text-muted-foreground">Loading…</p>}
      {workflows.error && <p className="text-destructive">{workflows.error.message}</p>}
      {workflows.data?.issues.length ? (
        <ul className="flex flex-col gap-1 text-sm text-destructive">
          {workflows.data.issues.map((issue) => (
            <li key={issue.file}>{issue.error}</li>
          ))}
        </ul>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {workflows.data?.workflows.map((workflow) => (
          <Button
            key={workflow.id}
            variant={workflow.id === selected ? 'default' : 'outline'}
            onClick={() => choose(workflow.id)}
          >
            {workflow.name}
            {workflow.builtin && ' (built-in)'}
          </Button>
        ))}
        <Button variant={selected === NEW ? 'default' : 'ghost'} onClick={() => choose(NEW)}>
          <Plus aria-hidden />
          New workflow
        </Button>
      </div>
      {notice && <p className="text-sm">{notice}</p>}
      {agents.data && selected && (
        <Card>
          <CardHeader>
            <CardTitle>{selected === NEW ? 'New workflow' : (summary?.name ?? selected)}</CardTitle>
          </CardHeader>
          <CardContent>
            {selected === NEW ? (
              <WorkflowEditor
                workflow={NEW_WORKFLOW}
                isNew
                builtin={false}
                agents={agents.data}
                onSaved={saved}
              />
            ) : (
              <WorkflowDetail
                workflowId={selected}
                builtin={summary?.builtin ?? false}
                agents={agents.data}
                onSaved={saved}
              />
            )}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
