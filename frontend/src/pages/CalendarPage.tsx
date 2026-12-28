import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  type CalendarView,
  addDays,
  dayKey,
  shift,
  startOfDay,
  toLocalInput,
  visibleDays,
} from '@/features/calendar/dates'
import { type PostAction, PostDetails } from '@/features/calendar/PostDetails'
import { STATUS_LABELS } from '@/features/calendar/status'
import { PostForm } from '@/features/calendar/PostForm'
import {
  type PostInput,
  type SocialPost,
  approvePost,
  cancelPost,
  createPost,
  getClient,
  listClients,
  listPosts,
  listReelRuns,
  rejectPost,
  submitPost,
  updatePost,
} from '@/lib/api'
import { cn } from '@/lib/utils'

const SELECT = 'h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm'
const TIME = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const HOUR = new Intl.DateTimeFormat(undefined, { timeStyle: 'short' })
const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: 'short' })
const MONTH = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' })
const DAY = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' })

function runAction(postId: string, action: PostAction): Promise<SocialPost> {
  switch (action.kind) {
    case 'submit':
      return submitPost(postId)
    case 'approve':
      return approvePost(postId, action.approvedBy)
    case 'reject':
      return rejectPost(postId, action.reason)
    case 'cancel':
      return cancelPost(postId)
  }
}

function tomorrowAtTen(): string {
  const day = addDays(startOfDay(new Date()), 1)
  day.setHours(10)
  return toLocalInput(day.toISOString())
}

export function CalendarPage() {
  const queryClient = useQueryClient()
  const clients = useQuery({ queryKey: ['clients'], queryFn: listClients })
  const [chosenClient, setChosenClient] = useState('')
  const clientId = chosenClient || clients.data?.clients[0]?.id || ''
  const [network, setNetwork] = useState('')
  const [view, setView] = useState<CalendarView>('month')
  const [anchor, setAnchor] = useState(() => startOfDay(new Date()))
  const [selected, setSelected] = useState<SocialPost | null>(null)
  const [editing, setEditing] = useState<'new' | SocialPost | null>(null)

  const days = visibleDays(view, anchor)
  const start = days[0].toISOString()
  const end = addDays(days[days.length - 1], 1).toISOString()
  const client = useQuery({
    queryKey: ['client', clientId],
    queryFn: () => getClient(clientId),
    enabled: clientId !== '',
  })
  const posts = useQuery({
    queryKey: ['posts', clientId, network, start, end],
    queryFn: () => listPosts(clientId, { network, start, end }),
    enabled: clientId !== '',
  })
  const runs = useQuery({
    queryKey: ['reel-runs', clientId],
    queryFn: () => listReelRuns(clientId),
    enabled: clientId !== '',
  })

  function refresh(post: SocialPost) {
    setSelected(post)
    void queryClient.invalidateQueries({ queryKey: ['posts', post.client_id] })
  }

  const save = useMutation({
    mutationFn: (input: PostInput) =>
      editing && editing !== 'new'
        ? updatePost(editing.post_id, input, editing.version)
        : createPost(input),
    onSuccess: (post) => {
      setEditing(null)
      refresh(post)
    },
  })
  const act = useMutation({
    mutationFn: ({ postId, action }: { postId: string; action: PostAction }) =>
      runAction(postId, action),
    onSuccess: refresh,
  })

  const accounts = client.data?.social ?? []
  const networks = [...new Set(accounts.map((account) => account.network))]
  const productions = (runs.data ?? []).filter((run) => run.status === 'completed')
  const byDay = new Map<string, SocialPost[]>()
  for (const post of posts.data ?? []) {
    const key = dayKey(new Date(post.scheduled_at))
    byDay.set(key, [...(byDay.get(key) ?? []), post])
  }
  const current = selected && posts.data?.find((post) => post.post_id === selected.post_id)
  // A list fetched before the last change may hold an older version.
  const shown = current && selected && current.version >= selected.version ? current : selected
  const today = dayKey(new Date())

  function chooseClient(value: string) {
    setChosenClient(value)
    setNetwork('')
    setSelected(null)
    setEditing(null)
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Calendar</h1>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm font-medium">
          Client
          <select
            value={clientId}
            onChange={(event) => chooseClient(event.target.value)}
            className={SELECT}
          >
            {(clients.data?.clients ?? []).map((option) => (
              <option key={option.id} value={option.id}>
                {option.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Network
          <select
            value={network}
            onChange={(event) => setNetwork(event.target.value)}
            className={SELECT}
          >
            <option value="">All networks</option>
            {networks.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
        <div className="flex gap-1" role="group" aria-label="View">
          {(['month', 'week'] as const).map((option) => (
            <Button
              key={option}
              type="button"
              variant={view === option ? 'default' : 'outline'}
              aria-pressed={view === option}
              onClick={() => setView(option)}
            >
              {option === 'month' ? 'Month' : 'Week'}
            </Button>
          ))}
        </div>
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label="Previous"
            onClick={() => setAnchor(shift(view, anchor, -1))}
          >
            <ChevronLeft />
          </Button>
          <Button type="button" variant="outline" onClick={() => setAnchor(startOfDay(new Date()))}>
            Today
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label="Next"
            onClick={() => setAnchor(shift(view, anchor, 1))}
          >
            <ChevronRight />
          </Button>
        </div>
        <Button
          type="button"
          disabled={accounts.length === 0}
          onClick={() => {
            setEditing('new')
            save.reset()
          }}
        >
          New post
        </Button>
      </div>
      {client.data && accounts.length === 0 && (
        <p className="text-sm text-muted-foreground">
          Add a social account to this client's profile to plan posts.
        </p>
      )}
      {(clients.error || posts.error) && (
        <p className="text-sm text-destructive">{(clients.error ?? posts.error)?.message}</p>
      )}

      <section
        aria-label={view === 'month' ? MONTH.format(anchor) : `Week of ${DAY.format(days[0])}`}
      >
        <h2 className="mb-2 font-medium">
          {view === 'month' ? MONTH.format(anchor) : `Week of ${DAY.format(days[0])}`}
        </h2>
        <div className="grid grid-cols-7 gap-px overflow-hidden rounded-lg border bg-border">
          {days.slice(0, 7).map((day) => (
            <div key={`head-${dayKey(day)}`} className="bg-background p-1 text-xs font-medium">
              {WEEKDAY.format(day)}
            </div>
          ))}
          {days.map((day) => {
            const key = dayKey(day)
            const outside = view === 'month' && day.getMonth() !== anchor.getMonth()
            return (
              <div
                key={key}
                data-day={key}
                className={cn(
                  'flex flex-col gap-1 bg-background p-1',
                  view === 'month' ? 'min-h-24' : 'min-h-64',
                  outside && 'bg-muted/50 text-muted-foreground',
                )}
              >
                <span className={cn('text-xs', key === today && 'font-semibold text-primary')}>
                  {DAY.format(day)}
                </span>
                {(byDay.get(key) ?? []).map((post) => (
                  <button
                    key={post.post_id}
                    type="button"
                    onClick={() => {
                      setSelected(post)
                      setEditing(null)
                      act.reset()
                    }}
                    className="truncate rounded border px-1 text-left text-xs hover:bg-muted"
                  >
                    {HOUR.format(new Date(post.scheduled_at))} {post.network} ·{' '}
                    {STATUS_LABELS[post.status]}
                  </button>
                ))}
              </div>
            )
          })}
        </div>
      </section>

      {editing && (
        <Card>
          <CardHeader>
            <CardTitle>{editing === 'new' ? 'New post' : 'Edit post'}</CardTitle>
            <CardDescription>
              Posts are published only after a person approves them. The simulated publisher never
              leaves this machine.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <PostForm
              key={editing === 'new' ? 'new' : editing.post_id}
              clientId={clientId}
              accounts={accounts}
              productions={productions}
              post={editing === 'new' ? null : editing}
              defaultTime={tomorrowAtTen()}
              saving={save.isPending}
              onSave={(input) => save.mutate(input)}
              onClose={() => setEditing(null)}
            />
            {save.error && (
              <p role="alert" className="text-sm text-destructive">
                {save.error.message}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {shown && !editing && (
        <Card>
          <CardHeader>
            <CardTitle>Post</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <PostDetails
              key={shown.post_id}
              post={shown}
              busy={act.isPending}
              timeFormat={TIME}
              onAction={(action) => act.mutate({ postId: shown.post_id, action })}
              onEdit={() => {
                setEditing(shown)
                save.reset()
              }}
              onHistoryEvent={() =>
                void queryClient.invalidateQueries({ queryKey: ['posts', shown.client_id] })
              }
            />
            {act.error && (
              <p role="alert" className="text-sm text-destructive">
                {act.error.message}
              </p>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
