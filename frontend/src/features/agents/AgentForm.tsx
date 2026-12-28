import { useMutation, useQuery } from '@tanstack/react-query'
import { Save } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { CheckboxGroup } from '@/features/agents/CheckboxGroup'
import {
  type AgentProfile,
  createAgentProfile,
  listSkills,
  listTools,
  PROVIDERS,
  type Provider,
  updateAgentProfile,
} from '@/lib/api'

const SELECT_CLASS = 'h-9 rounded-md border bg-transparent px-3 text-sm'

type AgentFormProps = {
  profile: AgentProfile
  isNew: boolean
  onSaved: (profile: AgentProfile) => void
}

export function AgentForm({ profile, isNew, onSaved }: AgentFormProps) {
  const skills = useQuery({ queryKey: ['skills'], queryFn: listSkills })
  const tools = useQuery({ queryKey: ['tools'], queryFn: listTools })
  const [draft, setDraft] = useState(profile)
  const [model, setModel] = useState(profile.model ?? '')
  const [permissions, setPermissions] = useState(() =>
    Object.entries(profile.permissions)
      .filter(([, granted]) => granted)
      .map(([permission]) => permission),
  )
  const save = useMutation({
    mutationFn: (next: AgentProfile) =>
      isNew ? createAgentProfile(next) : updateAgentProfile(next),
    onSuccess: onSaved,
  })
  const knownPermissions = [
    ...new Set((tools.data ?? []).flatMap((tool) => tool.permissions)),
  ].sort()

  function update(fields: Partial<AgentProfile>) {
    setDraft({ ...draft, ...fields })
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    save.mutate({
      ...draft,
      model: model.trim() === '' ? null : model.trim(),
      permissions: Object.fromEntries(permissions.map((permission) => [permission, true])),
    })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-id" className="text-sm font-medium">
            Agent id
          </label>
          <Input
            id="agent-id"
            value={draft.id}
            disabled={!isNew}
            onChange={(event) => update({ id: event.target.value })}
            placeholder="lowercase-with-dashes"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-name" className="text-sm font-medium">
            Name
          </label>
          <Input
            id="agent-name"
            value={draft.name}
            onChange={(event) => update({ name: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <label htmlFor="agent-role" className="text-sm font-medium">
            Role
          </label>
          <Input
            id="agent-role"
            value={draft.role}
            onChange={(event) => update({ role: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <label htmlFor="agent-description" className="text-sm font-medium">
            Description
          </label>
          <Textarea
            id="agent-description"
            value={draft.description}
            onChange={(event) => update({ description: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <label htmlFor="agent-instructions" className="text-sm font-medium">
            Instructions
          </label>
          <Textarea
            id="agent-instructions"
            value={draft.instructions}
            onChange={(event) => update({ instructions: event.target.value })}
            className="min-h-24 font-mono"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-provider" className="text-sm font-medium">
            Provider
          </label>
          <select
            id="agent-provider"
            className={SELECT_CLASS}
            value={draft.provider}
            onChange={(event) => update({ provider: event.target.value as Provider })}
          >
            {PROVIDERS.map((provider) => (
              <option key={provider} value={provider}>
                {provider}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-model" className="text-sm font-medium">
            Model
          </label>
          <Input
            id="agent-model"
            value={model}
            onChange={(event) => setModel(event.target.value)}
            placeholder="Provider default"
            className="font-mono"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-retries" className="text-sm font-medium">
            Max retries
          </label>
          <Input
            id="agent-retries"
            type="number"
            min={0}
            max={5}
            value={draft.limits.max_retries}
            onChange={(event) =>
              update({ limits: { ...draft.limits, max_retries: Number(event.target.value) } })
            }
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-timeout" className="text-sm font-medium">
            Timeout (seconds)
          </label>
          <Input
            id="agent-timeout"
            type="number"
            min={1}
            max={3600}
            value={draft.limits.timeout_seconds}
            onChange={(event) =>
              update({ limits: { ...draft.limits, timeout_seconds: Number(event.target.value) } })
            }
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="agent-status" className="text-sm font-medium">
            Status
          </label>
          <select
            id="agent-status"
            className={SELECT_CLASS}
            value={draft.status}
            onChange={(event) => update({ status: event.target.value as AgentProfile['status'] })}
          >
            <option value="active">active</option>
            <option value="disabled">disabled</option>
          </select>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Retries are saved with the agent but not applied yet. The simulated provider ignores the
        model.
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        <CheckboxGroup
          legend="Skills"
          name="skills"
          options={(skills.data?.skills ?? []).map((skill) => ({ id: skill.id, label: skill.id }))}
          checked={draft.skills}
          onChange={(checked) => update({ skills: checked })}
        />
        <CheckboxGroup
          legend="Tools"
          name="tools"
          options={(tools.data ?? []).map((tool) => ({ id: tool.id, label: tool.name }))}
          checked={draft.tools}
          onChange={(checked) => update({ tools: checked })}
        />
        <CheckboxGroup
          legend="Permissions"
          name="permissions"
          options={knownPermissions.map((permission) => ({ id: permission, label: permission }))}
          checked={permissions}
          onChange={setPermissions}
        />
      </div>
      {save.error && (
        <p role="alert" className="text-sm text-destructive">
          {save.error.message}
        </p>
      )}
      <Button type="submit" className="self-start" disabled={save.isPending}>
        <Save aria-hidden />
        {isNew ? 'Create agent' : 'Save agent'}
      </Button>
    </form>
  )
}
