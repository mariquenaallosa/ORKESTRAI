import {
  API_BASE,
  ApiError,
  getRun,
  runPath,
  type WorkflowId,
  type WorkflowRun,
  type WorkflowStepEvent,
} from '@/lib/api'

export type RunOutcome =
  | { kind: 'finished'; run: WorkflowRun }
  | { kind: 'unavailable'; message: string }

export type FollowRunOptions = {
  workflow?: WorkflowId
  onEvent: (event: WorkflowStepEvent, sequence: number) => void
  signal?: AbortSignal
  retryDelayMs?: number
  maxMissingAttempts?: number
}

type ServerSentEvent = { id: number; data: string }

/** Splits a server-sent event stream into frames that carry an id and data. */
export class EventStreamParser {
  private buffer = ''

  push(chunk: string): ServerSentEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, '\n')
    const frames = this.buffer.split('\n\n')
    this.buffer = frames.pop() ?? ''
    return frames.flatMap((frame) => {
      let id: number | null = null
      const data: string[] = []
      for (const line of frame.split('\n')) {
        if (line.startsWith('id:')) {
          id = Number(line.slice(3).trim())
        } else if (line.startsWith('data:')) {
          data.push(line.slice(5).replace(/^ /, ''))
        }
      }
      return id !== null && Number.isInteger(id) && data.length > 0
        ? [{ id, data: data.join('\n') }]
        : []
    })
  }
}

export function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(signal.reason)
      return
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    function onAbort() {
      clearTimeout(timer)
      reject(signal?.reason)
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

async function finishedOutcome(
  workflow: WorkflowId,
  runId: string,
  signal?: AbortSignal,
): Promise<RunOutcome | null> {
  try {
    const run = await getRun(workflow, runId, signal)
    return run && { kind: 'finished', run }
  } catch (error) {
    if (error instanceof ApiError && error.status === 500) {
      return { kind: 'unavailable', message: error.message }
    }
    throw error
  }
}

/**
 * Follows a background workflow run until it finishes.
 *
 * The server closes the stream when the run finishes or after its timeout, so
 * the client reconnects with Last-Event-ID until the run result is available.
 * Each event is delivered once, in sequence order.
 */
export async function followRun(
  runId: string,
  {
    workflow = 'copy-review',
    onEvent,
    signal,
    retryDelayMs = 500,
    maxMissingAttempts = 20,
  }: FollowRunOptions,
): Promise<RunOutcome> {
  let cursor = 0
  let missingAttempts = 0
  for (;;) {
    const headers: Record<string, string> = {}
    if (cursor > 0) {
      headers['Last-Event-ID'] = String(cursor)
    }
    const response = await fetch(
      `${API_BASE}${runPath(workflow, runId)}/events/stream`,
      { headers, signal },
    )

    if (response.status === 404) {
      // The background task may not have recorded its first event yet.
      missingAttempts += 1
      if (missingAttempts >= maxMissingAttempts) {
        const outcome = await finishedOutcome(workflow, runId, signal)
        if (outcome) {
          return outcome
        }
        throw new ApiError(404, 'Workflow events not found.')
      }
      await delay(retryDelayMs, signal)
      continue
    }
    if (!response.ok || !response.body) {
      throw new ApiError(response.status, 'Could not open the event stream.')
    }
    missingAttempts = 0

    const parser = new EventStreamParser()
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) {
        break
      }
      for (const frame of parser.push(value)) {
        if (frame.id > cursor) {
          cursor = frame.id
          onEvent(JSON.parse(frame.data) as WorkflowStepEvent, frame.id)
        }
      }
    }

    const outcome = await finishedOutcome(workflow, runId, signal)
    if (outcome) {
      return outcome
    }
    // Pause before reconnecting so a stream that closes early cannot spin.
    await delay(retryDelayMs, signal)
  }
}
