import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

describe('DashboardPage', () => {
  it('shows the backend status, registered agents, and finished runs', async () => {
    fakeBackend(({ url }) => {
      if (url === '/api/health') return json({ status: 'ok' })
      if (url === '/api/agents') return json([{ id: 'copywriter', provider: 'simulated' }])
      if (url === '/api/workflows/copy-review/runs') {
        return json([
          { run_id: 'run-1', status: 'cancelled', provider: 'simulated' },
          { run_id: 'run-2', status: 'interrupted', provider: 'unknown' },
        ])
      }
    })

    renderApp('/')

    expect(await screen.findByText('online')).toBeInTheDocument()
    expect(await screen.findByText('copywriter')).toBeInTheDocument()
    const run = (await screen.findByText('run-1')).closest('li')!
    expect(within(run).getByText('cancelled')).toBeInTheDocument()
    expect(within(run).queryByRole('link')).not.toBeInTheDocument()
    const interrupted = screen.getByText('run-2').closest('li')!
    expect(within(interrupted).getByText('interrupted')).toBeInTheDocument()
    expect(within(interrupted).getByRole('link', { name: 'Open to resume' })).toHaveAttribute(
      'href',
      '/control?run=run-2',
    )
  })

  it('shows the backend as offline and the API error when it cannot be reached', async () => {
    fakeBackend(({ url }) => {
      if (url === '/api/health') return json({ detail: 'Bad gateway' }, 502)
      if (url === '/api/agents') return json({ detail: 'Agents unavailable.' }, 500)
      if (url === '/api/workflows/copy-review/runs') return json([])
    })

    renderApp('/')

    expect(await screen.findByText('offline')).toBeInTheDocument()
    expect(await screen.findByText('Agents unavailable.')).toBeInTheDocument()
    expect(await screen.findByText('No finished runs yet.')).toBeInTheDocument()
  })
})
