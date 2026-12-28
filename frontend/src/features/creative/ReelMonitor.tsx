import { useMutation } from '@tanstack/react-query'
import { Square } from 'lucide-react'

import { RunStatusBadge } from '@/components/RunStatusBadge'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useFollowRun } from '@/features/control/useFollowRun'
import { latestProgress } from '@/features/creative/progress'
import { productionFiles, runFormats } from '@/features/creative/productions'
import { cancelReelRun, reelFileUrl, type WorkflowRun } from '@/lib/api'

function RenderProgress({ progress }: { progress: number | null }) {
  const percent = progress === null ? 0 : Math.round(progress * 100)
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-sm">
        <span id="render-progress-label" className="font-medium">
          Render progress
        </span>
        <span className="tabular-nums text-muted-foreground">
          {progress === null ? 'Waiting for the renderer…' : `${percent}%`}
        </span>
      </div>
      <div
        role="progressbar"
        aria-labelledby="render-progress-label"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={progress === null ? undefined : percent}
        className="h-2 overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full bg-primary transition-all" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}

function ReelResult({ run, clientId }: { run: WorkflowRun; clientId: string }) {
  const formats = runFormats(run)
  return (
    <section aria-label="Result" className="flex flex-col gap-4">
      <ul className="flex flex-wrap gap-4 text-sm">
        {run.steps.map((step) => (
          <li key={step.agent} className="flex items-center gap-2 capitalize">
            {step.agent} <RunStatusBadge status={step.status} />
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-start gap-6">
        {productionFiles(formats).map((files) => {
          const verifyStep = files.format === null ? 'verify' : `verify-${files.format}`
          const verify = run.steps.find((step) => step.agent === verifyStep)
          if (verify?.status !== 'completed') {
            return null
          }
          const probe = verify.tools.find((use) => use.tool === 'probe_media')?.output
          const label = files.format ?? 'reel'
          return (
            <div key={files.video} className="flex flex-col gap-3">
              <video
                controls
                src={reelFileUrl(run.run_id, clientId, files.video)}
                className="max-h-96 w-72 rounded-md bg-black object-contain"
                aria-label={files.format === null ? 'Rendered reel' : `Rendered ${label}`}
              />
              <img
                src={reelFileUrl(run.run_id, clientId, files.thumbnail)}
                alt={files.format === null ? 'Reel thumbnail' : `Thumbnail ${label}`}
                className="w-28 rounded-md"
              />
              {probe && (
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                  <dt className="text-muted-foreground">Resolution</dt>
                  <dd>
                    {probe.width}×{probe.height}
                  </dd>
                  <dt className="text-muted-foreground">Frame rate</dt>
                  <dd>{probe.fps} fps</dd>
                  <dt className="text-muted-foreground">Duration</dt>
                  <dd>{probe.duration_seconds} s</dd>
                  <dt className="text-muted-foreground">Codec</dt>
                  <dd>{probe.codec}</dd>
                  <dt className="text-muted-foreground">Audio</dt>
                  <dd>{probe.audio_codec ?? 'none'}</dd>
                </dl>
              )}
              <a
                href={reelFileUrl(run.run_id, clientId, files.video)}
                download
                className="text-sm underline underline-offset-4"
              >
                Download MP4
              </a>
            </div>
          )
        })}
      </div>
    </section>
  )
}

export function ReelMonitor({ runId, clientId }: { runId: string; clientId: string }) {
  const { events, outcome, error } = useFollowRun(runId, 'create-reel')
  const cancel = useMutation({ mutationFn: () => cancelReelRun(runId) })
  const running = outcome === null && error === null
  // Progress events update the bar; the list keeps the other events short.
  const milestones = events.filter((event) => event.status !== 'progress')

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Reel <code className="text-xs font-normal">{runId}</code>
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
        <RenderProgress progress={latestProgress(events)} />
        <section aria-label="Events">
          <h2 className="mb-2 text-sm font-medium">Events</h2>
          {milestones.length === 0 ? (
            <p className="text-sm text-muted-foreground">Waiting for events…</p>
          ) : (
            <ol className="flex flex-col gap-1 text-sm">
              {milestones.map((event, index) => (
                <li key={index} className="flex items-center gap-3">
                  <span className="w-28 font-medium">{event.step}</span>
                  <RunStatusBadge status={event.status} />
                  {event.tool && <code className="text-xs">{event.tool}</code>}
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
        {outcome?.kind === 'finished' && <ReelResult run={outcome.run} clientId={clientId} />}
      </CardContent>
    </Card>
  )
}
