import { useMutation } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { useSearchParams } from 'react-router'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import { RunMonitor } from '@/features/control/RunMonitor'
import { startCopyReviewRun } from '@/lib/api'

export function ControlCenterPage() {
  const [brief, setBrief] = useState('')
  const start = useMutation({ mutationFn: startCopyReviewRun })
  // ?run=<id> opens an earlier run, such as an interrupted one to resume.
  const [searchParams] = useSearchParams()
  const runId = start.data?.run_id ?? searchParams.get('run')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    start.mutate(brief)
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Control Center</h1>
      <Card>
        <CardHeader>
          <CardTitle>Copy review</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <label htmlFor="brief" className="text-sm font-medium">
              Brief
            </label>
            <Textarea
              id="brief"
              value={brief}
              onChange={(event) => setBrief(event.target.value)}
              placeholder="Write a launch post for a coffee subscription."
              rows={4}
            />
            {start.error && (
              <p role="alert" className="text-sm text-destructive">
                {start.error.message}
              </p>
            )}
            <Button
              type="submit"
              className="self-start"
              disabled={start.isPending || brief.trim() === ''}
            >
              <Play aria-hidden />
              Start run
            </Button>
          </form>
        </CardContent>
      </Card>
      {runId && <RunMonitor key={runId} runId={runId} />}
    </div>
  )
}
