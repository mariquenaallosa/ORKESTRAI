import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, describe, expect, it } from 'vitest'

import { eventStream, fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

// React Flow measures its container; jsdom has no layout, so give it one.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

function profile(id: string, name: string) {
  return {
    id,
    name,
    role: 'Role.',
    description: '',
    instructions: '',
    provider: 'simulated',
    model: null,
    skills: [],
    tools: [],
    permissions: {},
    limits: { max_retries: 0, timeout_seconds: 90 },
    status: 'active',
    version: 1,
  }
}

const AGENTS = [profile('copywriter', 'Copywriter'), profile('reviewer', 'Reviewer')]

const LAUNCH = {
  id: 'launch',
  name: 'Launch copy',
  description: '',
  nodes: [
    { id: 'draft', type: 'agent', agent: 'copywriter', position: { x: 0, y: 0 } },
    { id: 'review', type: 'agent', agent: 'reviewer', position: { x: 0, y: 120 } },
  ],
  edges: [{ source: 'draft', target: 'review' }],
  version: 2,
}

const COPY_REVIEW = {
  id: 'copy-review',
  name: 'Copy and review',
  description: '',
  nodes: [
    { id: 'copywriter', type: 'agent', agent: 'copywriter', position: { x: 0, y: 0 } },
    { id: 'reviewer', type: 'agent', agent: 'reviewer', position: { x: 0, y: 120 } },
  ],
  edges: [{ source: 'copywriter', target: 'reviewer' }],
  version: 1,
}

function summary(graph: typeof LAUNCH, builtin: boolean) {
  return { id: graph.id, name: graph.name, description: '', version: graph.version, builtin }
}

function backend(extra?: Parameters<typeof fakeBackend>[0]) {
  return fakeBackend((request) => {
    const answer = extra?.(request)
    if (answer) {
      return answer
    }
    if (request.method !== 'GET') {
      return undefined
    }
    const routes: Record<string, unknown> = {
      '/api/workflow-definitions': {
        workflows: [summary(COPY_REVIEW, true), summary(LAUNCH, false)],
        issues: [],
      },
      '/api/workflow-definitions/copy-review': COPY_REVIEW,
      '/api/workflow-definitions/launch': LAUNCH,
      '/api/agent-profiles': AGENTS,
    }
    return request.url in routes ? json(routes[request.url]) : undefined
  })
}

function event(step: string, status: string) {
  return { run_id: 'run-1', step, status, timestamp: '2026-12-28T10:00:00Z' }
}

describe('WorkflowsPage', () => {
  it('shows a built-in workflow as a read-only graph', async () => {
    backend()
    renderApp('/workflows')

    expect(await screen.findByLabelText('Workflow name')).toHaveValue('Copy and review')
    expect(screen.getByText(/Built-in workflow, defined in code/)).toBeInTheDocument()
    expect(screen.getByLabelText('Workflow canvas')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save workflow' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add node' })).not.toBeInTheDocument()
  })

  it('builds a workflow, reports validation errors and creates it', async () => {
    let created: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/workflows/validate') {
        const graph = body as typeof LAUNCH
        return json(
          graph.edges.length > 1
            ? { valid: false, errors: ['The workflow has a dependency cycle.'] }
            : { valid: true, errors: [] },
        )
      }
      if (url === '/api/workflow-definitions' && method === 'POST') {
        created = body
        return json({ ...(body as object), version: 1 }, 201)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/workflows')

    await user.click(await screen.findByRole('button', { name: 'New workflow' }))
    await user.type(screen.getByLabelText('Workflow id'), 'pair')
    await user.type(screen.getByLabelText('Workflow name'), 'Pair')
    await user.click(screen.getByRole('button', { name: 'Add node' }))
    await user.selectOptions(screen.getByLabelText('Agent to add'), 'reviewer')
    await user.click(screen.getByRole('button', { name: 'Add node' }))
    const connectForm = screen.getByRole('form', { name: 'Connect nodes' })
    await user.selectOptions(within(connectForm).getByLabelText('From node'), 'copywriter-1')
    await user.selectOptions(within(connectForm).getByLabelText('To node'), 'reviewer-1')
    await user.click(within(connectForm).getByRole('button', { name: 'Connect' }))
    await user.selectOptions(within(connectForm).getByLabelText('From node'), 'reviewer-1')
    await user.selectOptions(within(connectForm).getByLabelText('To node'), 'copywriter-1')
    await user.click(within(connectForm).getByRole('button', { name: 'Connect' }))
    await user.click(screen.getByRole('button', { name: 'Validate' }))

    expect(await screen.findByRole('alert', { name: 'Validation' })).toHaveTextContent(
      'The workflow has a dependency cycle.',
    )

    await user.click(screen.getByRole('button', { name: 'Remove edge reviewer-1 to copywriter-1' }))
    await user.click(screen.getByRole('button', { name: 'Validate' }))
    expect(await screen.findByText('The workflow is valid.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create workflow' }))

    expect(await screen.findByText('Saved version 1.')).toBeInTheDocument()
    expect(created).toEqual({
      id: 'pair',
      name: 'Pair',
      description: '',
      nodes: [
        { id: 'copywriter-1', type: 'agent', agent: 'copywriter', position: { x: 0, y: 0 } },
        { id: 'reviewer-1', type: 'agent', agent: 'reviewer', position: { x: 0, y: 120 } },
      ],
      edges: [{ source: 'copywriter-1', target: 'reviewer-1' }],
      version: 1,
    })
  })

  it('saves an edited workflow from the version it loaded', async () => {
    let saved: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/workflow-definitions/launch' && method === 'PUT') {
        saved = body
        return json({ ...(body as object), version: 3 })
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/workflows')

    await user.click(await screen.findByRole('button', { name: 'Launch copy' }))
    await user.click(await screen.findByRole('button', { name: 'Remove node review' }))
    await user.click(screen.getByRole('button', { name: 'Save workflow' }))

    expect(await screen.findByText('Saved version 3.')).toBeInTheDocument()
    expect(saved).toEqual({ ...LAUNCH, nodes: [LAUNCH.nodes[0]], edges: [] })
  })

  it('runs a saved workflow and shows each node state live', async () => {
    let started: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/workflows/launch/runs/background' && method === 'POST') {
        started = body
        return json({ run_id: 'run-1' }, 202)
      }
      if (url === '/api/workflows/launch/runs/run-1/events/stream') {
        return eventStream([
          { id: 1, data: event('draft', 'started') },
          { id: 2, data: event('draft', 'completed') },
          { id: 3, data: event('review', 'started') },
          { id: 4, data: event('review', 'failed') },
        ])
      }
      if (url === '/api/workflows/launch/runs/run-1') {
        return json({ run_id: 'run-1', provider: 'simulated', status: 'failed', steps: [] })
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/workflows')

    await user.click(await screen.findByRole('button', { name: 'Launch copy' }))
    await user.type(await screen.findByLabelText('Brief'), 'Write a coffee ad.')
    await user.click(screen.getByRole('button', { name: 'Run' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Run failed.')
    expect(started).toEqual({ brief: 'Write a coffee ad.' })
    const canvas = screen.getByLabelText('Workflow canvas')
    expect(within(canvas).getByText('draft · Copywriter · completed')).toBeInTheDocument()
    expect(within(canvas).getByText('review · Reviewer · failed')).toBeInTheDocument()
  })

  it('shows why the backend refused a run', async () => {
    backend(({ url, method }) => {
      if (url === '/api/workflows/launch/runs/background' && method === 'POST') {
        return json(
          { detail: "Invalid workflow: Node 'review' uses disabled agent 'reviewer'." },
          422,
        )
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/workflows')

    await user.click(await screen.findByRole('button', { name: 'Launch copy' }))
    await user.type(await screen.findByLabelText('Brief'), 'Brief.')
    await user.click(screen.getByRole('button', { name: 'Run' }))

    expect(await screen.findByText(/uses disabled agent 'reviewer'/)).toBeInTheDocument()
  })
})
