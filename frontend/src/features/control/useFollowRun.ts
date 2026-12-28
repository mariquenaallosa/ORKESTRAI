import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { runsQuery } from '@/features/dashboard/queries'
import type { WorkflowId, WorkflowStepEvent } from '@/lib/api'
import { followRun, type RunOutcome } from '@/lib/run-stream'

export type FollowedRun = {
  events: WorkflowStepEvent[]
  outcome: RunOutcome | null
  error: string | null
}

/** Streams one run's events. Remount with a new key to follow another run. */
export function useFollowRun(
  runId: string,
  workflow: WorkflowId = 'copy-review',
): FollowedRun {
  const queryClient = useQueryClient()
  const [state, setState] = useState<FollowedRun>({
    events: [],
    outcome: null,
    error: null,
  })

  useEffect(() => {
    const controller = new AbortController()
    followRun(runId, {
      workflow,
      signal: controller.signal,
      onEvent: (event) =>
        setState((current) => ({ ...current, events: [...current.events, event] })),
    })
      .then((outcome) => {
        setState((current) => ({ ...current, outcome }))
        void queryClient.invalidateQueries({ queryKey: runsQuery.queryKey })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }
        const message = error instanceof Error ? error.message : String(error)
        setState((current) => ({ ...current, error: message }))
      })
    return () => controller.abort()
  }, [runId, workflow, queryClient])

  return state
}
