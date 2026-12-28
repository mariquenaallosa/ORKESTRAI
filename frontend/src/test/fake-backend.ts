import { vi } from 'vitest'

export type Route = (request: {
  url: string
  method: string
  headers: Headers
  body: unknown
  rawBody: unknown
}) => Response | undefined

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export function eventStream(frames: { id: number; data: unknown }[]): Response {
  const text = frames
    .map(({ id, data }) => `id: ${id}\ndata: ${JSON.stringify(data)}\n\n`)
    .join('')
  return new Response(text, { headers: { 'Content-Type': 'text/event-stream' } })
}

/** Replaces fetch with routes that answer like the FastAPI backend. */
export function fakeBackend(route: Route) {
  const calls: { url: string; method: string; headers: Headers }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const headers = new Headers(init?.headers)
    calls.push({ url, method, headers })
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    const response = route({ url, method, headers, body, rawBody: init?.body })
    if (!response) {
      throw new Error(`Unexpected request: ${method} ${url}`)
    }
    return response
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}
