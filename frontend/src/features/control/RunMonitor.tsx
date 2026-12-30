import { useMutation } from '@tanstack/react-query'
import { RotateCcw, Square } from 'lucide-react'
import { useState } from 'react'

import { RunStatusBadge } from '@/components/RunStatusBadge'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { useFollowRun } from '@/features/control/useFollowRun'
import { cancelCopyReviewRun, resumeRun, type TokenUsage } from '@/lib/api'

const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' })

function usageText(usage: TokenUsage): string {
  const parts = [
    usage.prompt_tokens !== null && `${usage.prompt_tokens} in`,
    usage.completion_tokens !== null && `${usage.completion_tokens} out`,
  ].filter(Boolean)
  return `Tokens: ${parts.join(', ')}`
}

export function RunMonitor({ runId }: { runId: string }) {
  // A resumed run is followed again from its first event by a fresh card.
  const [generation, setGeneration] = useState(0)
  return (
    <FollowedRun
      key={generation}
      runId={runId}
      onResumed={() => setGeneration((current) => current + 1)}
    />
  )
}

function FollowedRun({ runId, onResumed }: { runId: string; onResumed: () => void }) {
  const { events, outcome, error } = useFollowRun(runId)
  const cancel = useMutation({ mutationFn: () => cancelCopyReviewRun(runId) })
  const resume = useMutation({
    mutationFn: () => resumeRun('copy-review', runId),
    onSuccess: onResumed,
  })
  const running = outcome === null && error === null
  const interrupted = outcome?.kind === 'finished' && outcome.run.status === 'interrupted'

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Run <code className="text-xs font-normal">{runId}</code>
        </CardTitle>
        <CardAction className="flex items-center gap-2">
          <RunStatusBadge
            status={
              outcome === null
                ? error === null
                  ? 'running'
                  : 'failed'
                : outcome.kind === 'finished'
                  ? outcome.run.status
                  : 'unavailable'
            }
          />
          {running && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => cancel.mutate()}
              disabled={cancel.isPending || cancel.isSuccess}
            >
              <Square aria-hidden />
              {cancel.isSuccess ? 'Cancelling…' : 'Cancel'}
            </Button>
          )}
          {interrupted && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => resume.mutate()}
              disabled={resume.isPending}
            >
              <RotateCcw aria-hidden />
              Resume
            </Button>
          )}
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {cancel.error && (
          <p role="alert" className="text-sm text-destructive">
            {cancel.error.message}
          </p>
        )}
        {resume.error && (
          <p role="alert" className="text-sm text-destructive">
            {resume.error.message}
          </p>
        )}
        {interrupted && (
          <Alert>
            <AlertTitle>Run interrupted</AlertTitle>
            <AlertDescription>
              The server stopped while this run was in progress. Resume it to run only the steps
              that had not finished.
            </AlertDescription>
          </Alert>
        )}
        <section aria-label="Events">
          <h2 className="mb-2 text-sm font-medium">Events</h2>
          {events.length === 0 ? (
            <p className="text-sm text-muted-foreground">Waiting for events…</p>
          ) : (
            <ol className="flex flex-col gap-1 text-sm">
              {events.map((event, index) => (
                <li key={index} className="flex items-center gap-3">
                  <time
                    dateTime={event.timestamp}
                    className="w-20 text-xs text-muted-foreground tabular-nums"
                  >
                    {timeFormat.format(new Date(event.timestamp))}
                  </time>
                  <span className="w-24 font-medium">{event.step}</span>
                  <RunStatusBadge status={event.status} />
                  {event.tool && <code className="text-xs">{event.tool}</code>}
                  {event.skills && event.skills.length > 0 && (
                    <span className="text-xs text-muted-foreground">
                      skills: {event.skills.join(', ')}
                    </span>
                  )}
                  {event.reason && (
                    <span className="text-xs text-muted-foreground">{event.reason}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
        {error && (
          <Alert variant="destructive">
            <AlertTitle>Lost track of the run</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {outcome?.kind === 'unavailable' && (
          <Alert variant="destructive">
            <AlertTitle>Result unavailable</AlertTitle>
            <AlertDescription>{outcome.message}</AlertDescription>
          </Alert>
        )}
        {outcome?.kind === 'finished' && (
          <section aria-label="Result" className="flex flex-col gap-4">
            <Separator />
            <p className="text-xs text-muted-foreground">
              Provider: {outcome.run.provider}
            </p>
            {outcome.run.steps.map((step) => (
              <div key={step.agent} className="flex flex-col gap-1">
                <h3 className="flex items-center gap-2 text-sm font-medium capitalize">
                  {step.agent} <RunStatusBadge status={step.status} />
                </h3>
                {step.usage && (
                  <p className="text-xs text-muted-foreground">{usageText(step.usage)}</p>
                )}
                {step.skills.length > 0 && (
                  <p className="text-xs text-muted-foreground">
                    Skills: {step.skills.join(', ')}
                  </p>
                )}
                {step.tools.map((use, index) => (
                  <p key={index} className="flex items-center gap-2 text-xs">
                    <code>{use.tool}</code>
                    <RunStatusBadge status={use.status} />
                    <span className="text-muted-foreground">
                      {use.output
                        ? Object.entries(use.output)
                            .map(([name, value]) => `${value} ${name}`)
                            .join(', ')
                        : use.reason}
                    </span>
                  </p>
                ))}
                {step.output && (
                  <p className="whitespace-pre-wrap rounded-md bg-muted p-3 text-sm">
                    {step.output}
                  </p>
                )}
              </div>
            ))}
          </section>
        )}
      </CardContent>
    </Card>
  )
}
