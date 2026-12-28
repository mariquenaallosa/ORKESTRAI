import type { WorkflowStepEvent } from '@/lib/api'

/** The latest progress the render reported, or null before the first report. */
export function latestProgress(events: WorkflowStepEvent[]): number | null {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const progress = events[index].progress
    if (progress !== undefined) {
      return progress
    }
  }
  return null
}
