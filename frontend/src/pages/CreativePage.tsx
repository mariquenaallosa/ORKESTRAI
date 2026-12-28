import { useMutation } from '@tanstack/react-query'
import { Clapperboard } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { ReelMonitor } from '@/features/creative/ReelMonitor'
import { startReelRun } from '@/lib/api'

export const TITLE_MAX_LENGTH = 60
export const SUBTITLE_MAX_LENGTH = 120

export function CreativePage() {
  const [title, setTitle] = useState('')
  const [subtitle, setSubtitle] = useState('')
  const start = useMutation({ mutationFn: startReelRun })
  const runId = start.data?.run_id

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    start.mutate({ title, subtitle })
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Creative</h1>
      <Card>
        <CardHeader>
          <CardTitle>Aldisco reel</CardTitle>
          <CardDescription>
            A 15-second 1080×1920 reel rendered locally with Remotion. It has no logo and no
            music.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <label htmlFor="reel-title" className="text-sm font-medium">
              Title
            </label>
            <Input
              id="reel-title"
              value={title}
              maxLength={TITLE_MAX_LENGTH}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Aldisco Summer Session"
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
              disabled={start.isPending || title.trim() === ''}
            >
              <Clapperboard aria-hidden />
              Render reel
            </Button>
          </form>
        </CardContent>
      </Card>
      {runId && <ReelMonitor key={runId} runId={runId} />}
    </div>
  )
}
