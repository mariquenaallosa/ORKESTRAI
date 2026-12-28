import { useMutation } from '@tanstack/react-query'
import { Square } from 'lucide-react'

import { RunStatusBadge } from '@/components/RunStatusBadge'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { useFollowRun } from '@/features/control/useFollowRun'
import { cancelCopyReviewRun } from '@/lib/api'

const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' })

export function RunMonitor({ runId }: { runId: string }) {
  const { events, outcome, error } = useFollowRun(runId)
  const cancel = useMutation({ mutationFn: () => cancelCopyReviewRun(runId) })
  const running = outcome === null && error === null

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
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {cancel.error && (
          <p role="alert" className="text-sm text-destructive">
            {cancel.error.message}
          </p>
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
