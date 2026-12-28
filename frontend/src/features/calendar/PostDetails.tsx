import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { PostEvent, PostStatus, SocialPost } from '@/lib/api'

import { STATUS_LABELS } from './status'
import { usePostHistory } from './usePostHistory'

const EDITABLE: PostStatus[] = ['draft', 'pending_approval', 'approved', 'rejected', 'failed']

export type PostAction =
  | { kind: 'submit' }
  | { kind: 'approve'; approvedBy: string }
  | { kind: 'reject'; reason: string }
  | { kind: 'cancel' }

type PostDetailsProps = {
  post: SocialPost
  busy: boolean
  timeFormat: Intl.DateTimeFormat
  onAction: (action: PostAction) => void
  onEdit: () => void
  onHistoryEvent: (event: PostEvent) => void
}

/** A post with the actions its status allows and its full history. */
export function PostDetails({
  post,
  busy,
  timeFormat,
  onAction,
  onEdit,
  onHistoryEvent,
}: PostDetailsProps) {
  const [approvedBy, setApprovedBy] = useState('')
  const [approveConfirmed, setApproveConfirmed] = useState(false)
  const [reason, setReason] = useState('')
  const [confirmingCancel, setConfirmingCancel] = useState(false)
  const history = usePostHistory(post.post_id, onHistoryEvent)
  const canApprove = approvedBy.trim() !== '' && approveConfirmed

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline">{STATUS_LABELS[post.status]}</Badge>
        <span className="text-sm text-muted-foreground">
          {post.network} · {post.account} · {timeFormat.format(new Date(post.scheduled_at))}
        </span>
      </div>
      <p className="whitespace-pre-wrap text-sm">{post.text}</p>
      {post.media_file && <p className="text-sm text-muted-foreground">Video: {post.media_file}</p>}
      {post.approved_by && (
        <p className="text-sm text-muted-foreground">Approved by {post.approved_by}</p>
      )}
      {post.result && <p className="text-sm">{post.result.message}</p>}

      <div className="flex flex-wrap gap-2">
        {EDITABLE.includes(post.status) && (
          <Button type="button" variant="outline" onClick={onEdit} disabled={busy}>
            Edit
          </Button>
        )}
        {post.status === 'draft' && (
          <Button type="button" onClick={() => onAction({ kind: 'submit' })} disabled={busy}>
            Submit for approval
          </Button>
        )}
        {EDITABLE.includes(post.status) && !confirmingCancel && (
          <Button
            type="button"
            variant="outline"
            onClick={() => setConfirmingCancel(true)}
            disabled={busy}
          >
            Cancel post
          </Button>
        )}
        {confirmingCancel && (
          <>
            <Button
              type="button"
              variant="destructive"
              onClick={() => onAction({ kind: 'cancel' })}
              disabled={busy}
            >
              Confirm cancellation
            </Button>
            <Button type="button" variant="outline" onClick={() => setConfirmingCancel(false)}>
              Keep post
            </Button>
          </>
        )}
      </div>

      {post.status === 'pending_approval' && (
        <section aria-label="Approval" className="flex flex-col gap-3 rounded-lg border p-3">
          <label htmlFor="approved-by" className="text-sm font-medium">
            Your name
          </label>
          <Input
            id="approved-by"
            value={approvedBy}
            maxLength={60}
            onChange={(event) => setApprovedBy(event.target.value)}
          />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={approveConfirmed}
              onChange={(event) => setApproveConfirmed(event.target.checked)}
            />
            I approve publishing this post at its scheduled time
          </label>
          <div>
            <Button
              type="button"
              disabled={busy || !canApprove}
              onClick={() => onAction({ kind: 'approve', approvedBy: approvedBy.trim() })}
            >
              Approve
            </Button>
          </div>
          <label htmlFor="reject-reason" className="text-sm font-medium">
            Reason to reject
          </label>
          <Input
            id="reject-reason"
            value={reason}
            maxLength={500}
            onChange={(event) => setReason(event.target.value)}
          />
          <div>
            <Button
              type="button"
              variant="outline"
              disabled={busy || reason.trim() === ''}
              onClick={() => onAction({ kind: 'reject', reason: reason.trim() })}
            >
              Reject
            </Button>
          </div>
        </section>
      )}

      <section aria-label="History" className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">History</h3>
        {history.error && <p className="text-sm text-destructive">{history.error}</p>}
        <ol className="flex flex-col gap-1 text-sm">
          {history.events.map((event) => (
            <li key={event.sequence}>
              <span className="text-muted-foreground">
                {timeFormat.format(new Date(event.timestamp))}
              </span>{' '}
              {event.action} by {event.actor}
              {event.from_status && ` · ${STATUS_LABELS[event.from_status]} →`}{' '}
              {STATUS_LABELS[event.to_status]}
              {event.reason && ` · ${event.reason}`}
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
