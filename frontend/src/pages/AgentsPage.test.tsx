import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

const COPYWRITER = {
  id: 'copywriter',
  name: 'Copywriter',
  role: 'Writes marketing drafts from a brief.',
  description: '',
  instructions: '',
  provider: 'simulated',
  model: null,
  skills: ['copywriting'],
  tools: ['text_stats'],
  permissions: { analyze_text: true },
  limits: { max_retries: 0, timeout_seconds: 90 },
  status: 'active',
  version: 2,
}

const RESEARCHER = { ...COPYWRITER, id: 'researcher', name: 'Researcher', version: 1 }

const TOOLS = [
  { id: 'text_stats', name: 'Text statistics', description: '', permissions: ['analyze_text'] },
  {
    id: 'make_thumbnail',
    name: 'Thumbnail',
    description: '',
    permissions: ['read_media', 'write_media'],
  },
]

const SKILLS = {
  skills: [
    { id: 'copywriting', name: 'copywriting', description: '', path: '' },
    { id: 'copy-review', name: 'copy-review', description: '', path: '' },
  ],
  issues: [],
}

function backend(extra?: Parameters<typeof fakeBackend>[0]) {
  return fakeBackend((request) => {
    const answer = extra?.(request)
    if (answer) {
      return answer
    }
    const { url, method } = request
    if (method !== 'GET') {
      return undefined
    }
    const routes: Record<string, unknown> = {
      '/api/agent-profiles': [COPYWRITER, RESEARCHER],
      '/api/agent-profiles/copywriter': COPYWRITER,
      '/api/agent-profiles/researcher': RESEARCHER,
      '/api/agent-profiles/copywriter/versions': [{ ...COPYWRITER, model: 'old:1b', version: 1 }],
      '/api/agent-profiles/researcher/versions': [],
      '/api/workflow-agents': { 'copy-review': ['copywriter', 'reviewer'] },
      '/api/tools': TOOLS,
      '/api/skills': SKILLS,
      '/api/teams': {
        teams: [{ id: 'content', name: 'Content team', description: '', members: ['copywriter'] }],
        issues: [],
      },
    }
    return url in routes ? json(routes[url]) : undefined
  })
}

describe('AgentsPage', () => {
  it('shows the selected agent, its workflows, assignments and history', async () => {
    backend()
    renderApp('/agents')

    expect(await screen.findByLabelText('Name')).toHaveValue('Copywriter')
    expect(screen.getByLabelText('Agent id')).toBeDisabled()
    expect(within(screen.getByText(/Used by:/)).getByText('copy-review')).toBeInTheDocument()
    expect(await screen.findByRole('checkbox', { name: 'copywriting' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'copy-review' })).not.toBeChecked()
    expect(await screen.findByRole('checkbox', { name: 'Text statistics' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'analyze_text' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'write_media' })).not.toBeChecked()
    const history = screen.getByRole('region', { name: 'Version history' })
    expect(await within(history).findByText(/v1: simulated, old:1b/)).toBeInTheDocument()
    expect(within(history).getByText('Current version: 2')).toBeInTheDocument()
  })

  it('warns that no workflow uses a new agent', async () => {
    backend()
    const user = userEvent.setup()
    renderApp('/agents')

    await user.click(await screen.findByRole('button', { name: 'Researcher' }))

    expect(await screen.findByText(/No workflow uses this agent yet/)).toBeInTheDocument()
  })

  it('saves an edited agent with its model, skills and permissions', async () => {
    let saved: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/agent-profiles/copywriter' && method === 'PUT') {
        saved = body
        return json({ ...(body as object), version: 3 })
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/agents')

    await user.type(await screen.findByLabelText('Model'), 'qwen2.5:7b')
    await user.selectOptions(screen.getByLabelText('Provider'), 'ollama')
    await user.click(await screen.findByRole('checkbox', { name: 'copy-review' }))
    await user.click(screen.getByRole('checkbox', { name: 'analyze_text' }))
    await user.click(screen.getByRole('checkbox', { name: 'read_media' }))
    await user.click(screen.getByRole('button', { name: 'Save agent' }))

    expect(await screen.findByText('Agent saved.')).toBeInTheDocument()
    expect(saved).toEqual({
      ...COPYWRITER,
      provider: 'ollama',
      model: 'qwen2.5:7b',
      skills: ['copywriting', 'copy-review'],
      permissions: { read_media: true },
    })
  })

  it('shows why the backend refused an agent', async () => {
    backend(({ url, method }) => {
      if (url === '/api/agent-profiles/copywriter' && method === 'PUT') {
        return json({ detail: 'This agent is used by a workflow and cannot be disabled.' }, 409)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/agents')

    await user.selectOptions(await screen.findByLabelText('Status'), 'disabled')
    await user.click(screen.getByRole('button', { name: 'Save agent' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This agent is used by a workflow and cannot be disabled.',
    )
  })

  it('creates a new agent', async () => {
    let created: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/agent-profiles' && method === 'POST') {
        created = body
        return json(body, 201)
      }
      if (url === '/api/agent-profiles/writer-two/versions') {
        return json([])
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/agents')

    await user.click(await screen.findByRole('button', { name: 'New agent' }))
    await user.type(screen.getByLabelText('Agent id'), 'writer-two')
    await user.type(screen.getByLabelText('Name'), 'Writer Two')
    await user.type(screen.getByLabelText('Role'), 'Writes.')
    await user.click(screen.getByRole('button', { name: 'Create agent' }))

    expect(await screen.findByText('Agent saved.')).toBeInTheDocument()
    expect(created).toMatchObject({
      id: 'writer-two',
      name: 'Writer Two',
      role: 'Writes.',
      provider: 'simulated',
      model: null,
      skills: [],
      permissions: {},
    })
  })

  it('duplicates an agent', async () => {
    let request: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/agent-profiles/copywriter/duplicate' && method === 'POST') {
        request = body
        return json({ ...COPYWRITER, id: 'copy-two', name: 'Copywriter (copy)', version: 1 }, 201)
      }
      if (url === '/api/agent-profiles/copy-two/versions') {
        return json([])
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/agents')

    const form = await screen.findByRole('form', { name: 'Duplicate agent' })
    await user.type(within(form).getByLabelText('New agent id'), 'copy-two')
    await user.click(within(form).getByRole('button', { name: 'Duplicate' }))

    expect(await screen.findByText('Duplicated as copy-two.')).toBeInTheDocument()
    expect(request).toEqual({ id: 'copy-two' })
  })

  it('edits a team of existing agents', async () => {
    let saved: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/teams/content' && method === 'PUT') {
        saved = body
        return json(body)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/agents')

    const team = await screen.findByRole('form', { name: 'Team' })
    expect(within(team).getByLabelText('Team name')).toHaveValue('Content team')
    await user.click(within(team).getByRole('checkbox', { name: 'Researcher' }))
    await user.click(within(team).getByRole('button', { name: 'Save team' }))

    expect(await screen.findByText('Team saved.')).toBeInTheDocument()
    expect(saved).toEqual({
      id: 'content',
      name: 'Content team',
      description: '',
      members: ['copywriter', 'researcher'],
    })
  })
})
