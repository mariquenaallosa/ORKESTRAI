import { useEffect, useState } from 'react'

import { type PostEvent, postHistoryStreamUrl } from '@/lib/api'
import { EventStreamParser, delay } from '@/lib/run-stream'

/**
 * Follow a post's history over server-sent events. The server closes each
 * stream after a while, so the hook reconnects from the last event it saw.
 * Mount it with `key={postId}` so another post starts from an empty list.
 */
export function usePostHistory(
  postId: string,
  onEvent: (event: PostEvent) => void,
  retryDelayMs = 1000,
) {
  const [events, setEvents] = useState<PostEvent[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let cursor = 0

    async function follow() {
      while (!signal.aborted) {
        const headers: Record<string, string> = {}
        if (cursor > 0) {
          headers['Last-Event-ID'] = String(cursor)
        }
        const response = await fetch(postHistoryStreamUrl(postId), { headers, signal })
        if (!response.ok || !response.body) {
          setError('The history is not available.')
          return
        }
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
        const parser = new EventStreamParser()
        for (;;) {
          const { done, value } = await reader.read()
          if (done) {
            break
          }
          for (const frame of parser.push(value)) {
            if (frame.id <= cursor) {
              continue
            }
            cursor = frame.id
            const event = JSON.parse(frame.data) as PostEvent
            setEvents((previous) => [...previous, event])
            onEvent(event)
          }
        }
        await delay(retryDelayMs, signal)
      }
    }

    follow().catch(() => {
      if (!signal.aborted) {
        setError('The history is not available.')
      }
    })
    return () => controller.abort()
    // onEvent may change on every render; the stream depends only on the post.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [postId, retryDelayMs])

  return { events, error }
}
