import type { PostStatus } from '@/lib/api'

export const STATUS_LABELS: Record<PostStatus, string> = {
  draft: 'Draft',
  pending_approval: 'Pending approval',
  approved: 'Approved',
  scheduled: 'Publishing',
  published: 'Published',
  failed: 'Failed',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
}
