import { useVideoConfig } from 'remotion'

import type { VideoConfig } from '../../render/protocol.ts'

export const FONT = '"Helvetica Neue", Helvetica, Arial, sans-serif'

/** Props every template receives from the render adapter. */
export type WithVideo = { video?: VideoConfig }

/**
 * Templates are designed at 1080x1920. Scale them to fit any other format
 * without cropping.
 */
export function useDesignScale(): number {
  const { width, height } = useVideoConfig()
  return Math.min(width / 1080, height / 1920)
}

/** The size of the frame's shorter side relative to 1080 px. */
export function useShortSideScale(): number {
  const { width, height } = useVideoConfig()
  return Math.min(width, height) / 1080
}
