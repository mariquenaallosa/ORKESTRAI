/**
 * Output formats shared by the adapter and the compositions. Free of Node
 * imports so the browser bundle can use it.
 */
/** Output formats by aspect ratio, in pixels. */
export const FORMATS = {
  '9x16': { width: 1080, height: 1920 },
  '4x5': { width: 1080, height: 1350 },
  '1x1': { width: 1080, height: 1080 },
  '16x9': { width: 1920, height: 1080 },
} as const
export type FormatId = keyof typeof FORMATS
export const FRAME_RATES = [24, 25, 30] as const
export const MIN_DURATION_SECONDS = 5
export const MAX_DURATION_SECONDS = 60
export const DEFAULT_FORMAT: FormatId = '9x16'
export const DEFAULT_FPS = 30
export const DEFAULT_DURATION_SECONDS = 15

export type VideoConfig = {
  width: number
  height: number
  fps: number
  durationInFrames: number
}
