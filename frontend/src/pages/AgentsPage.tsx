import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { AgentForm } from '@/features/agents/AgentForm'
import { AgentVersions, DuplicateAgent } from '@/features/agents/AgentHistory'
import { TeamsSection } from '@/features/agents/TeamsSection'
import { NEW_AGENT } from '@/features/agents/values'
import {
  type AgentProfile,
  getAgentProfile,
  listAgentProfiles,
  listWorkflowAgents,
} from '@/lib/api'

// Not a valid agent id, so it never collides with a real agent.
const NEW = ':new'

function AgentDetail({
  agentId,
  workflows,
  onSaved,
}: {
  agentId: string
  workflows: string[]
  onSaved: (profile: AgentProfile, notice: string) => void
}) {
  const profile = useQuery({
    queryKey: ['agent-profile', agentId],
    queryFn: () => getAgentProfile(agentId),
  })
  if (profile.isPending) {
    return <p className="text-sm text-muted-foreground">Loading…</p>
  }
  if (profile.error) {
    return <p className="text-sm text-destructive">{profile.error.message}</p>
  }
  return (
    <div className="flex flex-col gap-6">
      <p className="flex flex-wrap items-center gap-2 text-sm">
        {workflows.length === 0 ? (
          <span className="text-muted-foreground">
            No workflow uses this agent yet. It is saved as configuration only.
          </span>
        ) : (
          <>
            Used by:
            {workflows.map((workflow) => (
              <Badge key={workflow} variant="outline">
                {workflow}
              </Badge>
            ))}
          </>
        )}
      </p>
      <AgentForm
        key={`${agentId}:${profile.data.version}`}
        profile={profile.data}
        isNew={false}
        onSaved={(saved) => onSaved(saved, 'Agent saved.')}
      />
      <div className="grid gap-6 sm:grid-cols-2">
        <AgentVersions agentId={agentId} version={profile.data.version} />
        <DuplicateAgent
          agentId={agentId}
          onDuplicated={(copy) => onSaved(copy, `Duplicated as ${copy.id}.`)}
        />
      </div>
    </div>
  )
}

export function AgentsPage() {
  const queryClient = useQueryClient()
  const profiles = useQuery({ queryKey: ['agent-profiles'], queryFn: listAgentProfiles })
  const workflowAgents = useQuery({ queryKey: ['workflow-agents'], queryFn: listWorkflowAgents })
  const [chosen, setChosen] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const selected = chosen ?? profiles.data?.[0]?.id ?? null

  function choose(agentId: string) {
    setChosen(agentId)
    setNotice(null)
  }

  function saved(profile: AgentProfile, message: string) {
    queryClient.setQueryData(['agent-profile', profile.id], profile)
    void queryClient.invalidateQueries({ queryKey: ['agent-profiles'] })
    setChosen(profile.id)
    setNotice(message)
  }

  function workflowsUsing(agentId: string): string[] {
    return Object.entries(workflowAgents.data ?? {})
      .filter(([, agents]) => agents.includes(agentId))
      .map(([workflow]) => workflow)
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Agents</h1>
      {profiles.isPending && <p className="text-muted-foreground">Loading…</p>}
      {profiles.error && <p className="text-destructive">{profiles.error.message}</p>}
      <div className="flex flex-wrap gap-2">
        {profiles.data?.map((profile) => (
          <Button
            key={profile.id}
            variant={profile.id === selected ? 'default' : 'outline'}
            onClick={() => choose(profile.id)}
          >
            {profile.name}
            {profile.status === 'disabled' && ' (disabled)'}
          </Button>
        ))}
        <Button variant={selected === NEW ? 'default' : 'ghost'} onClick={() => choose(NEW)}>
          <Plus aria-hidden />
          New agent
        </Button>
      </div>
      {notice && <p className="text-sm">{notice}</p>}
      {selected === NEW ? (
        <Card>
          <CardHeader>
            <CardTitle>New agent</CardTitle>
          </CardHeader>
          <CardContent>
            <AgentForm
              profile={NEW_AGENT}
              isNew
              onSaved={(profile) => saved(profile, 'Agent saved.')}
            />
          </CardContent>
        </Card>
      ) : (
        selected && (
          <Card>
            <CardHeader>
              <CardTitle>Agent</CardTitle>
            </CardHeader>
            <CardContent>
              <AgentDetail
                agentId={selected}
                workflows={workflowsUsing(selected)}
                onSaved={saved}
              />
            </CardContent>
          </Card>
        )
      )}
      <TeamsSection agents={profiles.data ?? []} />
    </div>
  )
}
