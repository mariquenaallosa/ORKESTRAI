import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

const COLORS = {
  background: '#10141D',
  surface: '#1A2230',
  primary: '#8798FF',
  accent: '#61DAFB',
  text: '#E8EDF5',
  muted: '#94A3B8',
}

const ALDISCO = {
  id: 'aldisco',
  name: 'Aldisco',
  activity: ['Radio.'],
  colors: COLORS,
  fonts: [],
  audience: [],
  tone: ['Profesional.'],
  slogans: ['Lo viejo sí funciona.', 'Cultura vinilo. Cultura Aldisco.'],
  forbidden_slogans: ['Más música. Menos ruido'],
  restrictions: ['No inventar fechas ni artistas.'],
  social: [{ network: 'instagram', handle: '@aldisco' }],
  brand: '# Aldisco\n',
}

const ASSETS = [{ kind: 'logos', name: 'logo.png', size: 2048 }]

function backend(extra?: Parameters<typeof fakeBackend>[0]) {
  return fakeBackend((request) => {
    const answer = extra?.(request)
    if (answer) {
      return answer
    }
    const { url, method } = request
    if (url === '/api/clients' && method === 'GET') {
      return json({
        clients: [{ id: 'aldisco', name: 'Aldisco' }],
        issues: [
          {
            client: 'broken',
            message: 'client.yaml: could not read the profile.',
          },
        ],
      })
    }
    if (url === '/api/clients/aldisco' && method === 'GET') {
      return json(ALDISCO)
    }
    if (url === '/api/clients/aldisco/assets') {
      return json(ASSETS)
    }
    return undefined
  })
}

describe('ClientsPage', () => {
  it('lists clients and shows the selected profile, issues, and assets', async () => {
    backend()
    renderApp('/clients')

    expect(await screen.findByRole('button', { name: 'Aldisco' })).toBeInTheDocument()
    expect(screen.getByText(/could not read the profile/)).toBeInTheDocument()
    expect(await screen.findByLabelText('Name')).toHaveValue('Aldisco')
    expect(screen.getByLabelText('Client id')).toBeDisabled()
    expect(screen.getByLabelText('Slogans')).toHaveValue(
      'Lo viejo sí funciona.\nCultura vinilo. Cultura Aldisco.',
    )
    expect(screen.getByLabelText('Accent color')).toHaveValue('#61DAFB')
    const assets = await screen.findByRole('region', { name: 'Assets' })
    expect(within(assets).getByText('logo.png')).toBeInTheDocument()
    expect(within(assets).getByText('2.0 KB')).toBeInTheDocument()
  })

  it('saves an edited profile', async () => {
    let saved: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/clients/aldisco' && method === 'PUT') {
        saved = body
        return json(body)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/clients')

    const name = await screen.findByLabelText('Name')
    await user.clear(name)
    await user.type(name, 'Aldisco Radio')
    await user.type(screen.getByLabelText('Restrictions'), '\nNo publicar.')
    await user.click(screen.getByRole('button', { name: 'Save profile' }))

    expect(await screen.findByText('Profile saved.')).toBeInTheDocument()
    expect(saved).toEqual({
      ...ALDISCO,
      name: 'Aldisco Radio',
      restrictions: ['No inventar fechas ni artistas.', 'No publicar.'],
    })
  })

  it('creates a new client', async () => {
    let created: unknown
    backend(({ url, method, body }) => {
      if (url === '/api/clients' && method === 'POST') {
        created = body
        return json(body, 201)
      }
      if (url === '/api/clients/new-label') {
        return json(created)
      }
      if (url === '/api/clients/new-label/assets') {
        return json([])
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/clients')

    await user.click(await screen.findByRole('button', { name: 'New client' }))
    await user.type(screen.getByLabelText('Client id'), 'new-label')
    await user.type(screen.getByLabelText('Name'), 'New Label')
    await user.type(screen.getByLabelText('Slogans'), 'First slogan.')
    await user.click(screen.getByRole('button', { name: 'Create client' }))

    expect(await screen.findByText('Profile saved.')).toBeInTheDocument()
    expect(created).toMatchObject({
      id: 'new-label',
      name: 'New Label',
      slogans: ['First slogan.'],
      social: [],
    })
  })

  it('shows why the backend refused a profile', async () => {
    backend(({ url, method }) => {
      if (url === '/api/clients/aldisco' && method === 'PUT') {
        return json({ detail: 'The client id cannot change.' }, 422)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/clients')

    await user.click(await screen.findByRole('button', { name: 'Save profile' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('The client id cannot change.')
  })

  it('uploads an asset of the chosen kind', async () => {
    let upload: { url: string; file: unknown } | undefined
    backend(({ url, method, rawBody }) => {
      if (url === '/api/clients/aldisco/assets/photos' && method === 'POST') {
        upload = { url, file: (rawBody as FormData).get('file') }
        return json({ kind: 'photos', name: 'session.jpg', size: 4 }, 201)
      }
      return undefined
    })
    const user = userEvent.setup()
    renderApp('/clients')

    const assets = await screen.findByRole('region', { name: 'Assets' })
    await user.selectOptions(within(assets).getByLabelText('Asset kind'), 'photos')
    const file = new File(['jpeg'], 'session.jpg', { type: 'image/jpeg' })
    await user.upload(within(assets).getByLabelText('Asset file'), file)
    await user.click(within(assets).getByRole('button', { name: 'Upload' }))

    expect(await within(assets).findByText('Uploaded session.jpg.')).toBeInTheDocument()
    expect(upload?.file).toBeInstanceOf(File)
    expect((upload?.file as File).name).toBe('session.jpg')
  })
})
