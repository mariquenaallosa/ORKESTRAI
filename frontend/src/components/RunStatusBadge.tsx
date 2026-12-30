import { Badge } from '@/components/ui/badge'

const VARIANTS = {
  completed: 'default',
  started: 'secondary',
  progress: 'secondary',
  retrying: 'secondary',
  resumed: 'secondary',
  interrupted: 'outline',
  tool_completed: 'secondary',
  tool_denied: 'destructive',
  tool_failed: 'destructive',
  denied: 'destructive',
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
