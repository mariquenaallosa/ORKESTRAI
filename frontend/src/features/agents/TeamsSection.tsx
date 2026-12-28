import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Save } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { CheckboxGroup } from '@/features/agents/CheckboxGroup'
import { NEW_TEAM } from '@/features/agents/values'
import { type AgentProfile, createTeam, listTeams, type Team, updateTeam } from '@/lib/api'

// Not a valid team id, so it never collides with a real team.
const NEW = ':new'

type TeamFormProps = {
  team: Team
  isNew: boolean
  agents: AgentProfile[]
  onSaved: (team: Team) => void
}

function TeamForm({ team, isNew, agents, onSaved }: TeamFormProps) {
  const [draft, setDraft] = useState(team)
  const save = useMutation({
    mutationFn: (next: Team) => (isNew ? createTeam(next) : updateTeam(next)),
    onSuccess: onSaved,
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    save.mutate(draft)
  }

  return (
    <form onSubmit={submit} aria-label="Team" className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="team-id" className="text-sm font-medium">
            Team id
          </label>
          <Input
            id="team-id"
            value={draft.id}
            disabled={!isNew}
            onChange={(event) => setDraft({ ...draft, id: event.target.value })}
            placeholder="lowercase-with-dashes"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="team-name" className="text-sm font-medium">
            Team name
          </label>
          <Input
            id="team-name"
            value={draft.name}
            onChange={(event) => setDraft({ ...draft, name: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <label htmlFor="team-description" className="text-sm font-medium">
            Team description
          </label>
          <Input
            id="team-description"
            value={draft.description}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })}
          />
        </div>
      </div>
      <CheckboxGroup
        legend="Members"
        name="members"
        options={agents.map((agent) => ({ id: agent.id, label: agent.name }))}
        checked={draft.members}
        onChange={(members) => setDraft({ ...draft, members })}
      />
      <p className="text-xs text-muted-foreground">
        Teams group agents. They do not run as a team yet.
      </p>
      {save.error && (
        <p role="alert" className="text-sm text-destructive">
          {save.error.message}
        </p>
      )}
      <Button type="submit" className="self-start" disabled={save.isPending}>
        <Save aria-hidden />
        {isNew ? 'Create team' : 'Save team'}
      </Button>
    </form>
  )
}

export function TeamsSection({ agents }: { agents: AgentProfile[] }) {
  const queryClient = useQueryClient()
  const teams = useQuery({ queryKey: ['teams'], queryFn: listTeams })
  const [chosen, setChosen] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const selected = chosen ?? teams.data?.teams[0]?.id ?? NEW
  const team = teams.data?.teams.find((candidate) => candidate.id === selected)

  function choose(teamId: string) {
    setChosen(teamId)
    setNotice(null)
  }

  function saved(next: Team) {
    void queryClient.invalidateQueries({ queryKey: ['teams'] })
    setChosen(next.id)
    setNotice('Team saved.')
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Teams</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {teams.error && <p className="text-sm text-destructive">{teams.error.message}</p>}
        {teams.data?.issues.length ? (
          <ul className="flex flex-col gap-1 text-sm text-destructive">
            {teams.data.issues.map((issue) => (
              <li key={issue.file}>{issue.error}</li>
            ))}
          </ul>
        ) : null}
        <div className="flex flex-wrap gap-2">
          {teams.data?.teams.map((candidate) => (
            <Button
              key={candidate.id}
              variant={candidate.id === selected ? 'default' : 'outline'}
              onClick={() => choose(candidate.id)}
            >
              {candidate.name}
            </Button>
          ))}
          <Button variant={selected === NEW ? 'default' : 'ghost'} onClick={() => choose(NEW)}>
            <Plus aria-hidden />
            New team
          </Button>
        </div>
        {notice && <p className="text-sm">{notice}</p>}
        {teams.data && (selected === NEW || team) && (
          <TeamForm
            key={selected}
            team={team ?? NEW_TEAM}
            isNew={selected === NEW}
            agents={agents}
            onSaved={saved}
          />
        )}
      </CardContent>
    </Card>
  )
}
