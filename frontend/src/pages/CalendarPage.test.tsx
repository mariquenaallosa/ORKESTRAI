import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { dayKey } from '@/features/calendar/dates'
import type { SocialPost } from '@/lib/api'
import { type Route, eventStream, fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

const POST_ID = 'c0ffee00-0000-4000-8000-000000000001'
const RUN_ID = 'b4d3e2f1-0000-4000-8000-000000000002'
const TODAY = new Date()
TODAY.setHours(15, 30, 0, 0)

const CLIENTS = { clients: [{ id: 'aldisco', name: 'Aldisco' }], issues: [] }
const CLIENT = {
  id: 'aldisco',
  name: 'Aldisco',
  social: [
    { network: 'Instagram', handle: '@aldisco-test' },
    { network: 'TikTok', handle: '@aldisco-tt' },
  ],
}
const RUNS = [
  {
    run_id: RUN_ID,
    workflow_id: 'create-reel',
    status: 'completed',
    title: 'Viernes',
    campaign: '',
    formats: ['9x16'],
  },
]

function post(changes: Partial<SocialPost> = {}): SocialPost {
  return {
    post_id: POST_ID,
    client_id: 'aldisco',
    network: 'Instagram',
    account: '@aldisco-test',
    text: 'Sesión del viernes.',
    run_id: null,
    media_file: null,
    scheduled_at: TODAY.toISOString(),
    publisher: 'simulated',
    status: 'draft',
    version: 1,
    approved_by: null,
    result: null,
    created_at: TODAY.toISOString(),
    updated_at: TODAY.toISOString(),
    published_at: null,
    ...changes,
  }
}

function event(sequence: number, action: string, to_status: string, extra: object = {}) {
  return {
    post_id: POST_ID,
    sequence,
    action,
    from_status: null,
    to_status,
    actor: 'user',
    reason: null,
    timestamp: TODAY.toISOString(),
    ...extra,
  }
}

function backend(posts: SocialPost[], extra: Route = () => undefined) {
  return fakeBackend((request) => {
    const url = new URL(request.url, 'http://test')
    if (url.pathname === '/api/clients') return json(CLIENTS)
    if (url.pathname === '/api/clients/aldisco') return json(CLIENT)
    if (url.pathname === '/api/workflows/create-reel/runs') return json(RUNS)
    if (url.pathname === `/api/social/posts/${POST_ID}/history/stream`) {
      return eventStream([{ id: 1, data: event(1, 'created', 'draft') }])
    }
    const answer = extra(request)
    if (answer) return answer
    if (url.pathname === '/api/social/posts' && request.method === 'GET') return json(posts)
    return undefined
  })
}

describe('CalendarPage', () => {
  it('shows posts on their day and filters by network and range', async () => {
    const calls = backend([post()])
    renderApp('/calendar')
    const cell = await screen.findByText(/Instagram · Draft/)
    expect(cell.closest('[data-day]')).toHaveAttribute('data-day', dayKey(TODAY))
    expect(screen.getByRole('link', { name: 'Calendar' })).toBeInTheDocument()

    await userEvent.selectOptions(screen.getByLabelText('Network'), 'TikTok')
    await waitFor(() =>
      expect(calls.some((call) => call.url.includes('network=TikTok'))).toBe(true),
    )
    const listed = calls.filter((call) => call.url.startsWith('/api/social/posts?'))
    const query = new URL(listed[listed.length - 1].url, 'http://test').searchParams
    expect(query.get('client_id')).toBe('aldisco')
    expect(new Date(query.get('start')!).getDay()).toBe(1)

    await userEvent.click(screen.getByRole('button', { name: 'Week' }))
    expect(screen.getByRole('heading', { name: /^Week of/ })).toBeInTheDocument()
    expect(document.querySelectorAll('[data-day]')).toHaveLength(7)
  })

  it('creates a draft with an attached production', async () => {
    let created: unknown
    backend([], (request) => {
      if (request.url === '/api/social/posts' && request.method === 'POST') {
        created = request.body
        return json(post({ run_id: RUN_ID, media_file: 'reel.mp4' }), 201)
      }
      return undefined
    })
    renderApp('/calendar')
    const create = await screen.findByRole('button', { name: 'New post' })
    await waitFor(() => expect(create).toBeEnabled())
    await userEvent.click(create)
    const form = screen.getByRole('form', { name: 'Post' })
    await userEvent.selectOptions(within(form).getByLabelText('Account'), 'TikTok · @aldisco-tt')
    await userEvent.type(within(form).getByLabelText('Text'), 'Hola')
    await userEvent.selectOptions(within(form).getByLabelText('Production'), 'Viernes')
    await userEvent.click(within(form).getByRole('button', { name: 'Create draft' }))

    await screen.findByText('Video: reel.mp4')
    expect(created).toMatchObject({
      client_id: 'aldisco',
      network: 'TikTok',
      account: '@aldisco-tt',
      text: 'Hola',
      run_id: RUN_ID,
      media_file: 'reel.mp4',
      publisher: 'simulated',
    })
    expect((created as { scheduled_at: string }).scheduled_at).toMatch(/Z$/)
  })

  it('shows the reason the backend refuses a post', async () => {
    backend([], (request) => {
      if (request.url === '/api/social/posts' && request.method === 'POST') {
        return json({ detail: 'The meta publisher is not configured.' }, 422)
      }
      return undefined
    })
    renderApp('/calendar')
    const create = await screen.findByRole('button', { name: 'New post' })
    await waitFor(() => expect(create).toBeEnabled())
    await userEvent.click(create)
    const form = screen.getByRole('form', { name: 'Post' })
    await userEvent.type(within(form).getByLabelText('Text'), 'Hola')
    await userEvent.selectOptions(within(form).getByLabelText('Publisher'), 'meta')
    await userEvent.click(within(form).getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The meta publisher is not configured.',
    )
  })

  it('approves only with a name and an explicit confirmation', async () => {
    let approval: unknown
    backend([post({ status: 'pending_approval', version: 2 })], (request) => {
      if (request.url.endsWith('/approve')) {
        approval = request.body
        return json(post({ status: 'approved', version: 3, approved_by: 'Mariquena' }))
      }
      return undefined
    })
    renderApp('/calendar')
    await userEvent.click(await screen.findByText(/Pending approval/))
    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Your name'), 'Mariquena')
    expect(approve).toBeDisabled()
    await userEvent.click(screen.getByLabelText(/I approve publishing/))
    expect(screen.getByRole('button', { name: 'Reject' })).toBeDisabled()
    await userEvent.click(approve)
    await screen.findByText('Approved by Mariquena')
    expect(approval).toEqual({ approved_by: 'Mariquena', confirm: true })
  })

  it('rejects with a reason and shows the history', async () => {
    let rejection: unknown
    backend([post({ status: 'pending_approval' })], (request) => {
      if (request.url.endsWith('/reject')) {
        rejection = request.body
        return json(post({ status: 'rejected', version: 3 }))
      }
      return undefined
    })
    renderApp('/calendar')
    await userEvent.click(await screen.findByText(/Pending approval/))
    const history = screen.getByRole('region', { name: 'History' })
    expect(await within(history).findByText(/created by user/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Reason to reject'), 'Fecha sin confirmar.')
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(rejection).toEqual({ reason: 'Fecha sin confirmar.' }))
  })

  it('cancels only after confirming', async () => {
    const calls = backend([post()], (request) => {
      if (request.url.endsWith('/cancel')) {
        return json(post({ status: 'cancelled', version: 2 }))
      }
      return undefined
    })
    renderApp('/calendar')
    await userEvent.click(await screen.findByText(/Instagram · Draft/))
    await userEvent.click(screen.getByRole('button', { name: 'Cancel post' }))
    expect(calls.some((call) => call.url.endsWith('/cancel'))).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Confirm cancellation' }))
    await waitFor(() => expect(calls.some((call) => call.url.endsWith('/cancel'))).toBe(true))
  })
})
