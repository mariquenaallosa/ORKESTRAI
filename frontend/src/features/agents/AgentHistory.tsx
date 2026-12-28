import { useMutation, useQuery } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { type AgentProfile, duplicateAgentProfile, listAgentVersions } from '@/lib/api'

export function AgentVersions({ agentId, version }: { agentId: string; version: number }) {
  const versions = useQuery({
    // The current version is part of the key so a save refreshes the list.
    queryKey: ['agent-versions', agentId, version],
    queryFn: () => listAgentVersions(agentId),
  })
  return (
    <section aria-label="Version history" className="flex flex-col gap-2">
      <h2 className="text-sm font-medium">Version history</h2>
      <p className="text-xs text-muted-foreground">Current version: {version}</p>
      {versions.error && <p className="text-sm text-destructive">{versions.error.message}</p>}
      {versions.data?.length === 0 && (
        <p className="text-xs text-muted-foreground">No earlier versions.</p>
      )}
      <ul className="flex flex-col gap-1 text-sm">
        {versions.data
          ?.slice()
          .reverse()
          .map((old) => (
            <li key={old.version}>
              v{old.version}: {old.provider}, {old.model ?? 'default model'}, {old.status}
            </li>
          ))}
      </ul>
    </section>
  )
}

type DuplicateAgentProps = {
  agentId: string
  onDuplicated: (profile: AgentProfile) => void
}

export function DuplicateAgent({ agentId, onDuplicated }: DuplicateAgentProps) {
  const [id, setId] = useState('')
  const duplicate = useMutation({
    mutationFn: (newId: string) => duplicateAgentProfile(agentId, { id: newId }),
    onSuccess: onDuplicated,
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    duplicate.mutate(id.trim())
  }

  return (
    <form onSubmit={submit} aria-label="Duplicate agent" className="flex flex-col gap-2">
      <label htmlFor="duplicate-id" className="text-sm font-medium">
        New agent id
      </label>
      <div className="flex gap-2">
        <Input
          id="duplicate-id"
          value={id}
          onChange={(event) => setId(event.target.value)}
          placeholder="lowercase-with-dashes"
        />
        <Button type="submit" variant="outline" disabled={duplicate.isPending || id.trim() === ''}>
          <Copy aria-hidden />
          Duplicate
        </Button>
      </div>
      {duplicate.error && (
        <p role="alert" className="text-sm text-destructive">
          {duplicate.error.message}
        </p>
      )}
    </form>
  )
}
