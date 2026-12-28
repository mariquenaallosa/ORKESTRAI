/**
 * The render adapter protocol: one JSON request on stdin, JSON Lines events on
 * stdout. Kept free of Remotion imports so it can be tested on its own.
 */
import { isAbsolute } from 'node:path'

export const COMPOSITIONS = ['BrandReel'] as const
export type CompositionId = (typeof COMPOSITIONS)[number]

export const TITLE_MAX_LENGTH = 60
export const SUBTITLE_MAX_LENGTH = 120
export const SLOGAN_MAX_LENGTH = 60
export const COLOR_NAMES = ['background', 'surface', 'primary', 'accent', 'text', 'muted'] as const
export type BrandColors = Record<(typeof COLOR_NAMES)[number], string>
const HEX_COLOR = /^#[0-9A-Fa-f]{6}$/

export const EXIT_OK = 0
export const EXIT_RENDER_FAILED = 1
export const EXIT_INVALID_REQUEST = 2
export const EXIT_CANCELLED = 3

export type RenderRequest = {
  composition: CompositionId
  output: string
  props: { title: string; subtitle: string; slogan: string; colors: BrandColors }
}

export type RenderEvent =
  | { type: 'stage'; stage: 'browser' | 'bundling' | 'rendering' }
  | {
      type: 'progress'
      progress: number
      renderedFrames: number
      encodedFrames: number
      totalFrames: number
    }
  | { type: 'completed'; output: string }
  | { type: 'cancelled' }
  | { type: 'error'; message: string }

export class InvalidRequest extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'InvalidRequest'
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function boundedText(value: unknown, field: string, min: number, max: number): string {
  if (typeof value !== 'string') {
    throw new InvalidRequest(`${field} must be a string.`)
  }
  const text = value.trim()
  if (text.length < min || text.length > max) {
    throw new InvalidRequest(`${field} must have ${min} to ${max} characters.`)
  }
  return text
}

function parseColors(value: unknown): BrandColors {
  if (!isRecord(value)) {
    throw new InvalidRequest('colors must be an object.')
  }
  const extra = Object.keys(value).filter(
    (key) => !(COLOR_NAMES as readonly string[]).includes(key),
  )
  if (extra.length > 0) {
    throw new InvalidRequest(`Unknown colors: ${extra.join(', ')}.`)
  }
  const colors = {} as BrandColors
  for (const name of COLOR_NAMES) {
    const color = value[name]
    if (typeof color !== 'string' || !HEX_COLOR.test(color)) {
      throw new InvalidRequest(`colors.${name} must be a hex color like #10141D.`)
    }
    colors[name] = color
  }
  return colors
}

/** Validate the request JSON. Unknown keys are rejected so typos fail loudly. */
export function parseRequest(raw: string): RenderRequest {
  let data: unknown
  try {
    data = JSON.parse(raw)
  } catch {
    throw new InvalidRequest('The request is not valid JSON.')
  }
  if (!isRecord(data)) {
    throw new InvalidRequest('The request must be a JSON object.')
  }
  const extra = Object.keys(data).filter(
    (key) => !['composition', 'output', 'props'].includes(key),
  )
  if (extra.length > 0) {
    throw new InvalidRequest(`Unknown fields: ${extra.join(', ')}.`)
  }
  const { composition, output, props } = data
  if (!COMPOSITIONS.includes(composition as CompositionId)) {
    throw new InvalidRequest('Unknown composition.')
  }
  if (typeof output !== 'string' || !isAbsolute(output) || !output.endsWith('.mp4')) {
    throw new InvalidRequest('output must be an absolute path to an .mp4 file.')
  }
  if (!isRecord(props)) {
    throw new InvalidRequest('props must be an object.')
  }
  const extraProps = Object.keys(props).filter(
    (key) => !['title', 'subtitle', 'slogan', 'colors'].includes(key),
  )
  if (extraProps.length > 0) {
    throw new InvalidRequest(`Unknown props: ${extraProps.join(', ')}.`)
  }
  return {
    composition: composition as CompositionId,
    output,
    props: {
      title: boundedText(props.title, 'title', 1, TITLE_MAX_LENGTH),
      subtitle: boundedText(props.subtitle, 'subtitle', 0, SUBTITLE_MAX_LENGTH),
      slogan: boundedText(props.slogan, 'slogan', 1, SLOGAN_MAX_LENGTH),
      colors: parseColors(props.colors),
    },
  }
}

/**
 * Remotion reports progress many times per frame. Emit an event only when the
 * whole percentage changes, plus the final 100 %, to keep the log small.
 */
export class ProgressThrottle {
  private lastPercent = -1

  shouldEmit(progress: number): boolean {
    const percent = Math.floor(progress * 100)
    if (percent <= this.lastPercent) {
      return false
    }
    this.lastPercent = percent
    return true
  }
}

export function formatEvent(event: RenderEvent): string {
  return `${JSON.stringify(event)}\n`
}
