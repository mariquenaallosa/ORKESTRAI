import type { FormatId, WorkflowRun } from '@/lib/api'

export type ProductionFiles = {
  /** Null for a run with one format, which keeps the original names. */
  format: FormatId | null
  video: string
  thumbnail: string
}

/** The files each format of a run writes, matching the backend's names. */
export function productionFiles(formats: FormatId[]): ProductionFiles[] {
  if (formats.length <= 1) {
    return [{ format: null, video: 'reel.mp4', thumbnail: 'thumbnail.jpg' }]
  }
  return formats.map((format) => ({
    format,
    video: `reel-${format}.mp4`,
    thumbnail: `thumbnail-${format}.jpg`,
  }))
}

/** The formats a finished run rendered, read from its step names. */
export function runFormats(run: WorkflowRun): FormatId[] {
  return run.steps
    .filter((step) => step.agent.startsWith('render-'))
    .map((step) => step.agent.slice('render-'.length) as FormatId)
}
