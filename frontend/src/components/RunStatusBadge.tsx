import { Badge } from '@/components/ui/badge'

const VARIANTS = {
  completed: 'default',
  started: 'secondary',
  running: 'secondary',
  skipped: 'outline',
  cancelled: 'outline',
  failed: 'destructive',
  unavailable: 'destructive',
} as const

export type DisplayStatus = keyof typeof VARIANTS

export function RunStatusBadge({ status }: { status: DisplayStatus }) {
  return <Badge variant={VARIANTS[status]}>{status}</Badge>
}
