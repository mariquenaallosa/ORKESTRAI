import { describe, expect, it } from 'vitest'

import type { WorkflowRun, WorkflowStepEvent } from '@/lib/api'
import { EventStreamParser, followRun } from '@/lib/run-stream'
import { eventStream, fakeBackend, json } from '@/test/fake-backend'

const RUN_ID = '6b1f3c3e-8a51-4c8e-9a4f-0d2b7f1e6a11'
const STREAM = `/api/workflows/copy-review/runs/${RUN_ID}/events/stream`
const DETAIL = `/api/workflows/copy-review/runs/${RUN_ID}`

function event(step: WorkflowStepEvent['step'], status: WorkflowStepEvent['status']) {
  return { run_id: RUN_ID, step, status, timestamp: '2026-12-27T12:00:00Z' }
}

const COMPLETED_RUN: WorkflowRun = {
  run_id: RUN_ID,
  provider: 'simulated',
  status: 'completed',
  steps: [
    { agent: 'copywriter', status: 'completed', output: 'Draft', skills: [], tools: [] },
    { agent: 'reviewer', status: 'completed', output: 'Review', skills: [], tools: [] },
  ],
}

describe('EventStreamParser', () => {
  it('joins frames split across chunks and ignores frames without an id', () => {
    const parser = new EventStreamParser()
    expect(parser.push('id: 1\nda')).toEqual([])
    expect(parser.push('ta: {"a":1}\r\n\r\n: comment\n\nid: 2\ndata: x\n\n')).toEqual([
      { id: 1, data: '{"a":1}' },
      { id: 2, data: 'x' },
    ])
  })
})

describe('followRun', () => {
  it('waits for the first event, resumes after a timeout, and returns the result', async () => {
    let streamOpens = 0
    let detailReads = 0
    const calls = fakeBackend(({ url }) => {
      if (url === STREAM) {
        streamOpens += 1
        if (streamOpens === 1) {
          return json({ detail: 'Workflow events not found.' }, 404)
        }
        if (streamOpens === 2) {
          // The server timed out before the run finished.
          return eventStream([
            { id: 1, data: event('copywriter', 'started') },
            { id: 2, data: event('copywriter', 'completed') },
          ])
        }
        // A replayed frame is ignored even if the server sends it again.
        return eventStream([
          { id: 2, data: event('copywriter', 'completed') },
          { id: 3, data: event('reviewer', 'started') },
          { id: 4, data: event('reviewer', 'completed') },
        ])
      }
      if (url === DETAIL) {
        detailReads += 1
        return detailReads === 1
          ? json({ detail: 'Workflow run not found.' }, 404)
          : json(COMPLETED_RUN)
      }
    })
    const received: [number, string][] = []

    const outcome = await followRun(RUN_ID, {
      retryDelayMs: 0,
      onEvent: (received_event, sequence) =>
        received.push([sequence, `${received_event.step}/${received_event.status}`]),
    })

    expect(outcome).toEqual({ kind: 'finished', run: COMPLETED_RUN })
    expect(received).toEqual([
      [1, 'copywriter/started'],
      [2, 'copywriter/completed'],
      [3, 'reviewer/started'],
      [4, 'reviewer/completed'],
    ])
    const lastEventIds = calls
      .filter((call) => call.url === STREAM)
      .map((call) => call.headers.get('Last-Event-ID'))
    expect(lastEventIds).toEqual([null, null, '2'])
  })

  it('reports a run whose result could not be saved', async () => {
    fakeBackend(({ url }) => {
      if (url === STREAM) {
        return eventStream([{ id: 1, data: event('copywriter', 'started') }])
      }
      if (url === DETAIL) {
        return json({ detail: 'Workflow result could not be saved.' }, 500)
      }
    })

    const outcome = await followRun(RUN_ID, { onEvent: () => {} })

    expect(outcome).toEqual({
      kind: 'unavailable',
      message: 'Workflow result could not be saved.',
    })
  })

  it('pauses before reconnecting to a stream that closed early', async () => {
    let streamOpens = 0
    fakeBackend(({ url }) => {
      if (url === STREAM) {
        streamOpens += 1
        return eventStream([{ id: 1, data: event('copywriter', 'started') }])
      }
      if (url === DETAIL) {
        return json({ detail: 'Workflow run not found.' }, 404)
      }
    })
    const controller = new AbortController()

    const following = followRun(RUN_ID, {
      onEvent: () => {},
      signal: controller.signal,
      retryDelayMs: 10_000,
    })
    await new Promise((resolve) => setTimeout(resolve, 50))
    controller.abort()

    await expect(following).rejects.toThrow()
    expect(streamOpens).toBe(1)
  })

  it('gives up when the run never records an event', async () => {
    fakeBackend(({ url }) => {
      if (url === STREAM || url === DETAIL) {
        return json({ detail: 'Not found.' }, 404)
      }
    })

    await expect(
      followRun(RUN_ID, { onEvent: () => {}, retryDelayMs: 0, maxMissingAttempts: 3 }),
    ).rejects.toThrow('Workflow events not found.')
  })
})
