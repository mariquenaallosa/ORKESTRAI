import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { latestProgress } from '@/features/creative/progress'
import { eventStream, fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

const RUN_ID = 'b4d3e2f1-0000-4000-8000-000000000002'
const REELS = '/api/workflows/create-reel/runs'

function event(step: string, status: string, extra: object = {}) {
  return { run_id: RUN_ID, step, status, timestamp: '2026-12-28T12:00:00Z', ...extra }
}

const CLIENTS = {
  clients: [
    { id: 'aldisco', name: 'Aldisco' },
    { id: 'test-label', name: 'Test Label' },
  ],
  issues: [],
}

const PROBE = { width: 1080, height: 1920, fps: 30, duration_seconds: 15, codec: 'h264' }

describe('CreativePage', () => {
  it('renders a reel with real progress and shows the preview and its data', async () => {
    const calls = fakeBackend(({ url, method, body }) => {
      if (url === '/api/clients') {
        return json(CLIENTS)
      }
      if (url === `${REELS}/background` && method === 'POST') {
        expect(body).toEqual({
          client_id: 'test-label',
          title: 'Summer Session',
          subtitle: 'Vinyl culture',
        })
        return json({ run_id: RUN_ID }, 202)
      }
      if (url === `${REELS}/${RUN_ID}/events/stream`) {
        return eventStream([
          { id: 1, data: event('render', 'started', { skills: ['brand-reel'] }) },
          { id: 2, data: event('render', 'progress', { progress: 0.25 }) },
          { id: 3, data: event('render', 'progress', { progress: 1 }) },
          { id: 4, data: event('render', 'tool_completed', { tool: 'remotion_render' }) },
          { id: 5, data: event('render', 'completed') },
          { id: 6, data: event('verify', 'started', { skills: ['brand-reel'] }) },
          { id: 7, data: event('verify', 'tool_completed', { tool: 'probe_media' }) },
          { id: 8, data: event('verify', 'completed') },
        ])
      }
      if (url === `${REELS}/${RUN_ID}`) {
        return json({
          run_id: RUN_ID,
          provider: 'remotion',
          status: 'completed',
          steps: [
            { agent: 'render', status: 'completed', output: 'reel.mp4', skills: [], tools: [] },
            {
              agent: 'verify',
              status: 'completed',
              output: '1080×1920, 30 fps, 15.0 s, h264',
              skills: [],
              tools: [{ tool: 'probe_media', status: 'completed', output: PROBE }],
            },
          ],
        })
      }
      if (url === '/api/workflows/copy-review/runs') {
        return json([])
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/creative')

    const start = screen.getByRole('button', { name: 'Render reel' })
    expect(start).toBeDisabled()
    const client = screen.getByLabelText('Client')
    expect(await within(client).findByRole('option', { name: 'Test Label' })).toBeInTheDocument()
    expect(client).toHaveValue('aldisco')
    await user.selectOptions(client, 'test-label')
    await user.type(screen.getByLabelText('Title'), 'Summer Session')
    await user.type(screen.getByLabelText('Subtitle'), 'Vinyl culture')
    await user.click(start)

    const video = await screen.findByLabelText('Rendered reel')
    expect(video).toHaveAttribute('src', `${REELS}/${RUN_ID}/files/reel.mp4?client_id=test-label`)
    expect(screen.getByRole('img', { name: 'Reel thumbnail' })).toHaveAttribute(
      'src',
      `${REELS}/${RUN_ID}/files/thumbnail.jpg?client_id=test-label`,
    )
    const progress = screen.getByRole('progressbar', { name: 'Render progress' })
    expect(progress).toHaveAttribute('aria-valuenow', '100')
    expect(screen.getByText('1080×1920')).toBeInTheDocument()
    expect(screen.getByText('30 fps')).toBeInTheDocument()
    expect(screen.getByText('15 s')).toBeInTheDocument()
    const events = within(screen.getByRole('region', { name: 'Events' })).getAllByRole(
      'listitem',
    )
    // Progress events drive the bar instead of filling the list.
    expect(events).toHaveLength(6)
    expect(calls.some((call) => call.url.endsWith('/files/reel.mp4'))).toBe(false)
  })

  it('shows a failed render without a preview', async () => {
    fakeBackend(({ url, method }) => {
      if (url === '/api/clients') {
        return json(CLIENTS)
      }
      if (url === `${REELS}/background` && method === 'POST') {
        return json({ run_id: RUN_ID }, 202)
      }
      if (url === `${REELS}/${RUN_ID}/events/stream`) {
        return eventStream([
          { id: 1, data: event('render', 'started') },
          { id: 2, data: event('render', 'tool_failed', { tool: 'remotion_render' }) },
          { id: 3, data: event('render', 'failed', { reason: 'render_error' }) },
          { id: 4, data: event('verify', 'skipped') },
        ])
      }
      if (url === `${REELS}/${RUN_ID}`) {
        return json({
          run_id: RUN_ID,
          provider: 'remotion',
          status: 'failed',
          steps: [
            { agent: 'render', status: 'failed', skills: [], tools: [] },
            { agent: 'verify', status: 'skipped', skills: [], tools: [] },
          ],
        })
      }
      if (url === '/api/workflows/copy-review/runs') {
        return json([])
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Aldisco' })
    await user.type(screen.getByLabelText('Title'), 'Summer Session')
    await user.click(screen.getByRole('button', { name: 'Render reel' }))

    const result = await screen.findByRole('region', { name: 'Result' })
    expect(within(result).getAllByText('failed')).toHaveLength(1)
    expect(screen.getByText('render_error')).toBeInTheDocument()
    expect(screen.queryByLabelText('Rendered reel')).not.toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Render progress' })).not.toHaveAttribute(
      'aria-valuenow',
    )
  })

  it('needs a client before it can render', async () => {
    fakeBackend(({ url }) =>
      url === '/api/clients' ? json({ clients: [], issues: [] }) : undefined,
    )
    const user = userEvent.setup()
    renderApp('/creative')

    expect(await screen.findByText('Create a client first.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Title'), 'Summer Session')
    expect(screen.getByRole('button', { name: 'Render reel' })).toBeDisabled()
  })

  it('reports that another render is running', async () => {
    fakeBackend(({ url, method }) => {
      if (url === '/api/clients') {
        return json(CLIENTS)
      }
      if (url === `${REELS}/background` && method === 'POST') {
        return json({ detail: 'A render is already running.' }, 409)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Aldisco' })
    await user.type(screen.getByLabelText('Title'), 'Summer Session')
    await user.click(screen.getByRole('button', { name: 'Render reel' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A render is already running.')
  })
})

describe('latestProgress', () => {
  it('returns the newest progress report', () => {
    expect(latestProgress([])).toBeNull()
    expect(
      latestProgress([
        event('render', 'progress', { progress: 0.2 }),
        event('render', 'progress', { progress: 0.7 }),
        event('render', 'completed'),
      ] as never),
    ).toBe(0.7)
  })
})
