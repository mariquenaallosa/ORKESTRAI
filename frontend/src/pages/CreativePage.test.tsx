import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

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

const CATALOG = {
  templates: [
    { id: 'BrandReel', name: 'Brand reel', description: '', fields: ['title', 'subtitle'] },
    { id: 'TitleCard', name: 'Title card', description: '', fields: ['title', 'text'] },
    { id: 'LowerThird', name: 'Lower third', description: '', fields: ['name', 'role'] },
  ],
  formats: [
    { id: '9x16', width: 1080, height: 1920 },
    { id: '4x5', width: 1080, height: 1350 },
    { id: '1x1', width: 1080, height: 1080 },
    { id: '16x9', width: 1920, height: 1080 },
  ],
  frame_rates: [24, 25, 30],
  min_duration_seconds: 5,
  max_duration_seconds: 60,
}

const ASSETS = [
  { kind: 'logos', name: 'Logo.png', size: 10 },
  { kind: 'audio', name: 'song.mp3', size: 10 },
  { kind: 'photos', name: 'cover.jpg', size: 10 },
]

/** The page's supporting requests: templates, the client's assets and productions. */
function creativeRoutes(url: string, runs: unknown[] = []): Response | undefined {
  if (url === '/api/creative/templates') {
    return json(CATALOG)
  }
  if (url.startsWith('/api/clients/') && url.endsWith('/assets')) {
    return json(ASSETS)
  }
  if (url.startsWith(`${REELS}?client_id=`)) {
    return json(runs)
  }
  return undefined
}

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
          template: 'BrandReel',
          formats: ['9x16'],
          fps: 30,
          duration_seconds: 15,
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
      return creativeRoutes(url)
    })
    const user = userEvent.setup()
    renderApp('/creative')

    const start = await screen.findByRole('button', { name: 'Render reel' })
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
    const result = screen.getByRole('region', { name: 'Result' })
    expect(within(result).getByText('1080×1920')).toBeInTheDocument()
    expect(within(result).getByText('30 fps')).toBeInTheDocument()
    expect(within(result).getByText('15 s')).toBeInTheDocument()
    const events = within(screen.getByRole('region', { name: 'Events' })).getAllByRole('listitem')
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
      return creativeRoutes(url)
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
      url === '/api/clients' ? json({ clients: [], issues: [] }) : creativeRoutes(url),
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
      return creativeRoutes(url)
    })
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Aldisco' })
    await user.type(screen.getByLabelText('Title'), 'Summer Session')
    await user.click(screen.getByRole('button', { name: 'Render reel' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A render is already running.')
  })
})

describe('CreativePage productions', () => {
  it('renders several formats with logo, captions and confirmed music', async () => {
    let brief: unknown
    fakeBackend(({ url, method, body, rawBody }) => {
      if (url === '/api/clients') {
        return json(CLIENTS)
      }
      if (url === '/api/creative/captions/parse' && method === 'POST') {
        expect(rawBody).toBeInstanceOf(FormData)
        return json({ captions: [{ start: 0, end: 2.5, text: 'Hola\nAldisco' }] })
      }
      if (url === `${REELS}/background` && method === 'POST') {
        brief = body
        return json({ run_id: RUN_ID }, 202)
      }
      if (url === `${REELS}/${RUN_ID}/events/stream`) {
        return eventStream([{ id: 1, data: event('verify-1x1', 'completed') }])
      }
      if (url === `${REELS}/${RUN_ID}`) {
        const verify = (format: string, width: number, height: number) => ({
          agent: `verify-${format}`,
          status: 'completed',
          skills: [],
          tools: [
            {
              tool: 'probe_media',
              status: 'completed',
              output: { ...PROBE, width, height, audio_codec: 'aac' },
            },
          ],
        })
        return json({
          run_id: RUN_ID,
          provider: 'remotion',
          status: 'completed',
          steps: [
            { agent: 'render-9x16', status: 'completed', skills: [], tools: [] },
            verify('9x16', 1080, 1920),
            { agent: 'render-1x1', status: 'completed', skills: [], tools: [] },
            verify('1x1', 1080, 1080),
          ],
        })
      }
      return creativeRoutes(url)
    })
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Logo.png' })
    await user.type(screen.getByLabelText('Title'), 'Summer')
    await user.type(screen.getByLabelText('Campaign'), 'Verano')
    await user.click(screen.getByRole('checkbox', { name: '1080×1080' }))
    await user.selectOptions(screen.getByLabelText('Logo'), 'Logo.png')
    expect(screen.getByLabelText('Music')).not.toHaveTextContent('cover.jpg')
    await user.selectOptions(screen.getByLabelText('Music'), 'song.mp3')
    const render = screen.getByRole('button', { name: 'Render reel' })
    // Music cannot be used without confirming the rights.
    expect(render).toBeDisabled()
    await user.click(
      screen.getByRole('checkbox', { name: 'Tengo los derechos de uso de este audio' }),
    )
    await user.upload(
      screen.getByLabelText('Subtitle file'),
      new File(['1\n00:00:00,000 --> 00:00:02,500\nHola\n'], 'subs.srt'),
    )
    expect(await screen.findByDisplayValue('0-2.5 Hola | Aldisco')).toBeInTheDocument()
    await user.click(render)

    expect(await screen.findByLabelText('Rendered 1x1')).toHaveAttribute(
      'src',
      `${REELS}/${RUN_ID}/files/reel-1x1.mp4?client_id=aldisco`,
    )
    expect(screen.getByLabelText('Rendered 9x16')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Thumbnail 1x1' })).toHaveAttribute(
      'src',
      `${REELS}/${RUN_ID}/files/thumbnail-1x1.jpg?client_id=aldisco`,
    )
    expect(screen.getAllByText('aac')).toHaveLength(2)
    expect(brief).toEqual({
      client_id: 'aldisco',
      title: 'Summer',
      template: 'BrandReel',
      formats: ['9x16', '1x1'],
      fps: 30,
      duration_seconds: 15,
      campaign: 'Verano',
      logo: 'Logo.png',
      captions: [{ start: 0, end: 2.5, text: 'Hola\nAldisco' }],
      music: {
        file: 'song.mp3',
        volume: 0.8,
        fade_seconds: 1,
        rights_confirmation: 'Tengo los derechos de uso de este audio',
      },
    })
  })

  it('asks for a name on lower thirds and reports invalid typed captions', async () => {
    fakeBackend(({ url }) => (url === '/api/clients' ? json(CLIENTS) : creativeRoutes(url)))
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Lower third' })
    await user.selectOptions(screen.getByLabelText('Template'), 'LowerThird')
    await user.type(screen.getByLabelText('Title'), 'Interview')
    const render = screen.getByRole('button', { name: 'Render reel' })
    expect(render).toBeDisabled()
    await user.type(screen.getByLabelText('Name'), 'Ana')
    expect(render).toBeEnabled()
    expect(screen.queryByLabelText('Subtitle')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('Captions'), 'hola')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Line 1: write start-end text, like 0-2.5 Hello.',
    )
    expect(render).toBeDisabled()
  })

  it('shows a preview frame and the backend validation message', async () => {
    const createObjectURL = vi.fn(() => 'blob:preview')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }))
    let previews = 0
    fakeBackend(({ url, method, body }) => {
      if (url === '/api/clients') {
        return json(CLIENTS)
      }
      if (url === '/api/creative/preview' && method === 'POST') {
        previews += 1
        if (previews === 1) {
          expect(body).toMatchObject({ seconds: 3, brief: { title: 'Summer' } })
          return new Response(new Blob(['png']), { headers: { 'Content-Type': 'image/png' } })
        }
        return json(
          { detail: [{ msg: 'Value error, The preview time must be within the video.' }] },
          422,
        )
      }
      return creativeRoutes(url)
    })
    const user = userEvent.setup()
    renderApp('/creative')

    await screen.findByRole('option', { name: 'Aldisco' })
    await user.type(screen.getByLabelText('Title'), 'Summer')
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByRole('img', { name: 'Preview frame' })).toHaveAttribute(
      'src',
      'blob:preview',
    )
    await user.clear(screen.getByLabelText('Preview at (s)'))
    await user.type(screen.getByLabelText('Preview at (s)'), '20')
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The preview time must be within the video.',
    )
    vi.unstubAllGlobals()
  })

  it('lists finished productions grouped by campaign', async () => {
    const runs = [
      {
        run_id: 'r1',
        status: 'completed',
        provider: 'remotion',
        title: 'Old reel',
        campaign: '',
        formats: ['9x16'],
      },
      {
        run_id: 'r2',
        status: 'completed',
        provider: 'remotion',
        title: 'Summer',
        campaign: 'Verano',
        formats: ['9x16', '1x1'],
      },
      {
        run_id: 'r3',
        status: 'failed',
        provider: 'remotion',
        title: 'Broken',
        campaign: 'Verano',
        formats: ['4x5'],
      },
    ]
    fakeBackend(({ url }) => (url === '/api/clients' ? json(CLIENTS) : creativeRoutes(url, runs)))
    renderApp('/creative')

    const verano = await screen.findByRole('region', { name: 'Verano' })
    expect(within(verano).getByText('Summer')).toBeInTheDocument()
    expect(within(verano).getByText('Broken')).toBeInTheDocument()
    expect(within(verano).getByRole('link', { name: '1x1' })).toHaveAttribute(
      'href',
      `${REELS}/r2/files/reel-1x1.mp4?client_id=aldisco`,
    )
    // A failed run offers no download.
    expect(within(verano).queryByRole('link', { name: '4x5' })).not.toBeInTheDocument()
    const other = screen.getByRole('region', { name: 'No campaign' })
    expect(within(other).getByRole('link', { name: '9x16' })).toHaveAttribute(
      'href',
      `${REELS}/r1/files/reel.mp4?client_id=aldisco`,
    )
    const regions = screen.getAllByRole('region').map((region) => region.getAttribute('aria-label'))
    expect(regions.indexOf('Verano')).toBeLessThan(regions.indexOf('No campaign'))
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
