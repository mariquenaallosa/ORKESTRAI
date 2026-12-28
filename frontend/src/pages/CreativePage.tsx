import { useMutation, useQuery } from '@tanstack/react-query'
import { Clapperboard } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { ReelMonitor } from '@/features/creative/ReelMonitor'
import { listClients, startReelRun } from '@/lib/api'

export const TITLE_MAX_LENGTH = 60
export const SUBTITLE_MAX_LENGTH = 120

export function CreativePage() {
  const clients = useQuery({ queryKey: ['clients'], queryFn: listClients })
  const [chosenClient, setChosenClient] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [subtitle, setSubtitle] = useState('')
  const start = useMutation({ mutationFn: startReelRun })
  const run = start.data
  // Default to the first client until the user picks one.
  const clientId = chosenClient ?? clients.data?.clients[0]?.id ?? ''

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    start.mutate({ client_id: clientId, title, subtitle })
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Creative</h1>
      <Card>
        <CardHeader>
          <CardTitle>Brand reel</CardTitle>
          <CardDescription>
            A 15-second 1080×1920 reel rendered locally with Remotion in the client's colors and
            first slogan. It has no logo and no music.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <label htmlFor="reel-client" className="text-sm font-medium">
              Client
            </label>
            <select
              id="reel-client"
              value={clientId}
              onChange={(event) => setChosenClient(event.target.value)}
              className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm"
            >
              {clients.data?.clients.map((client) => (
                <option key={client.id} value={client.id}>
                  {client.name}
                </option>
              ))}
            </select>
            {clients.data?.clients.length === 0 && (
              <p className="text-sm text-muted-foreground">Create a client first.</p>
            )}
            {clients.error && <p className="text-sm text-destructive">{clients.error.message}</p>}
            <label htmlFor="reel-title" className="text-sm font-medium">
              Title
            </label>
            <Input
              id="reel-title"
              value={title}
              maxLength={TITLE_MAX_LENGTH}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Summer Session"
            />
            <label htmlFor="reel-subtitle" className="text-sm font-medium">
              Subtitle
            </label>
            <Input
              id="reel-subtitle"
              value={subtitle}
              maxLength={SUBTITLE_MAX_LENGTH}
              onChange={(event) => setSubtitle(event.target.value)}
              placeholder="Radio, streaming, and vinyl culture"
            />
            {start.error && (
              <p role="alert" className="text-sm text-destructive">
                {start.error.message}
              </p>
            )}
            <Button
              type="submit"
              className="self-start"
              disabled={start.isPending || title.trim() === '' || clientId === ''}
            >
              <Clapperboard aria-hidden />
              Render reel
            </Button>
          </form>
        </CardContent>
      </Card>
      {run && (
        <ReelMonitor
          key={run.run_id}
          runId={run.run_id}
          clientId={start.variables?.client_id ?? clientId}
        />
      )}
    </div>
  )
}
