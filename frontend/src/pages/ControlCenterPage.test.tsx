import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { eventStream, fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

const RUN_ID = 'a3c2d1e0-0000-4000-8000-000000000001'
const RUNS = '/api/workflows/copy-review/runs'

function event(step: string, status: string) {
  return { run_id: RUN_ID, step, status, timestamp: '2026-12-27T12:00:00Z' }
}

describe('ControlCenterPage', () => {
  it('starts a run, streams its events, and shows the result', async () => {
    const calls = fakeBackend(({ url, method, body }) => {
      if (url === `${RUNS}/background` && method === 'POST') {
        expect(body).toEqual({ brief: 'Launch post' })
        return json({ run_id: RUN_ID }, 202)
      }
      if (url === `${RUNS}/${RUN_ID}/events/stream`) {
        return eventStream([
          { id: 1, data: { ...event('copywriter', 'started'), skills: ['copywriting'] } },
          { id: 2, data: { ...event('copywriter', 'tool_completed'), tool: 'text_stats' } },
          { id: 3, data: event('copywriter', 'completed') },
          { id: 4, data: { ...event('reviewer', 'started'), skills: ['copy-review'] } },
          { id: 5, data: event('reviewer', 'completed') },
        ])
      }
      if (url === `${RUNS}/${RUN_ID}`) {
        return json({
          run_id: RUN_ID,
          provider: 'simulated',
          status: 'completed',
          steps: [
            {
              agent: 'copywriter',
              status: 'completed',
              output: 'Fresh coffee, every week.',
              skills: ['copywriting'],
              tools: [
                {
                  tool: 'text_stats',
                  status: 'completed',
                  output: { words: 4, characters: 25, lines: 1 },
                  reason: null,
                },
              ],
            },
            {
              agent: 'reviewer',
              status: 'completed',
              output: 'Clear and on brief.',
              skills: ['copy-review'],
              tools: [],
            },
          ],
        })
      }
      if (url === RUNS) return json([])
    })
    const user = userEvent.setup()
    renderApp('/control')

    const start = screen.getByRole('button', { name: 'Start run' })
    expect(start).toBeDisabled()
    await user.type(screen.getByLabelText('Brief'), 'Launch post')
    await user.click(start)

    expect(await screen.findByText('Fresh coffee, every week.')).toBeInTheDocument()
    expect(screen.getByText('Clear and on brief.')).toBeInTheDocument()
    const events = within(screen.getByRole('region', { name: 'Events' })).getAllByRole(
      'listitem',
    )
    expect(events.map((item) => item.textContent)).toEqual([
      expect.stringContaining('copywriterstartedskills: copywriting'),
      expect.stringContaining('copywritertool_completedtext_stats'),
      expect.stringContaining('copywritercompleted'),
      expect.stringContaining('reviewerstartedskills: copy-review'),
      expect.stringContaining('reviewercompleted'),
    ])
    const result = screen.getByRole('region', { name: 'Result' })
    expect(within(result).getByText('Skills: copywriting')).toBeInTheDocument()
    expect(within(result).getByText('4 words, 25 characters, 1 lines')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    expect(calls.filter((call) => call.method === 'POST')).toHaveLength(1)
  })

  it('cancels a running run and shows it as cancelled', async () => {
    let cancelled = false
    const calls = fakeBackend(({ url, method }) => {
      if (url === `${RUNS}/background`) return json({ run_id: RUN_ID }, 202)
      if (url === `${RUNS}/${RUN_ID}/cancel` && method === 'POST') {
        cancelled = true
        return new Response(null, { status: 202 })
      }
      if (url === `${RUNS}/${RUN_ID}/events/stream`) {
        return eventStream(
          cancelled
            ? [
                { id: 1, data: event('copywriter', 'started') },
                { id: 2, data: event('workflow', 'cancelled') },
              ]
            : [{ id: 1, data: event('copywriter', 'started') }],
        )
      }
      if (url === `${RUNS}/${RUN_ID}`) {
        return cancelled
          ? json({
              run_id: RUN_ID,
              provider: 'simulated',
              status: 'cancelled',
              steps: [{ agent: 'copywriter', status: 'cancelled', skills: [], tools: [] }],
            })
          : json({ detail: 'Workflow run not found.' }, 404)
      }
      if (url === RUNS) return json([])
    })
    const user = userEvent.setup()
    renderApp('/control')

    await user.type(screen.getByLabelText('Brief'), 'Launch post')
    await user.click(screen.getByRole('button', { name: 'Start run' }))
    await user.click(await screen.findByRole('button', { name: 'Cancel' }))

    const result = await screen.findByRole('region', { name: 'Result' })
    expect(within(result).getByText('cancelled')).toBeInTheDocument()
    expect(calls.filter((call) => call.url.endsWith('/cancel'))).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /Cancel/ })).not.toBeInTheDocument()
  })

  it('opens an interrupted run and resumes it', async () => {
    let resumed = false
    const calls = fakeBackend(({ url, method }) => {
      if (url === `${RUNS}/${RUN_ID}/resume` && method === 'POST') {
        resumed = true
        return json({ run_id: RUN_ID }, 202)
      }
      if (url === `${RUNS}/${RUN_ID}/events/stream`) {
        const interrupted = [
          { id: 1, data: event('copywriter', 'started') },
          { id: 2, data: event('copywriter', 'completed') },
          { id: 3, data: event('reviewer', 'started') },
          { id: 4, data: event('workflow', 'interrupted') },
        ]
        return eventStream(
          resumed
            ? [
                ...interrupted,
                { id: 5, data: event('workflow', 'resumed') },
                { id: 6, data: event('reviewer', 'started') },
                { id: 7, data: event('reviewer', 'completed') },
              ]
            : interrupted,
        )
      }
      if (url === `${RUNS}/${RUN_ID}`) {
        const draft = {
          agent: 'copywriter',
          status: 'completed',
          output: 'Fresh coffee, every week.',
          skills: [],
          tools: [],
          usage: { prompt_tokens: 12, completion_tokens: 5 },
        }
        return json(
          resumed
            ? {
                run_id: RUN_ID,
                provider: 'mixed',
                status: 'completed',
                steps: [
                  draft,
                  {
                    agent: 'reviewer',
                    status: 'completed',
                    output: 'Clear.',
                    skills: [],
                    tools: [],
                  },
                ],
              }
            : { run_id: RUN_ID, provider: 'unknown', status: 'interrupted', steps: [draft] },
        )
      }
      if (url === RUNS) return json([])
    })
    const user = userEvent.setup()
    renderApp(`/control?run=${RUN_ID}`)

    expect(await screen.findByText('Run interrupted')).toBeInTheDocument()
    expect(screen.getByText('Tokens: 12 in, 5 out')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Resume' }))

    expect(await screen.findByText('Clear.')).toBeInTheDocument()
    expect(screen.queryByText('Run interrupted')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Resume' })).not.toBeInTheDocument()
    const events = screen.getByRole('region', { name: 'Events' })
    expect(within(events).getByText('resumed')).toBeInTheDocument()
    expect(calls.filter((call) => call.url.endsWith('/resume'))).toHaveLength(1)
  })

  it('shows the API error when the run cannot start', async () => {
    fakeBackend(({ url }) => {
      if (url === `${RUNS}/background`) {
        // FastAPI reports validation errors as a list of issues.
        return json({ detail: [{ msg: 'String should have at least 1 character' }] }, 422)
      }
    })
    const user = userEvent.setup()
    renderApp('/control')

    await user.type(screen.getByLabelText('Brief'), 'x')
    await user.click(screen.getByRole('button', { name: 'Start run' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Request failed with status 422.')
  })
})
