/**
 * The render adapter protocol: one JSON request on stdin, JSON Lines events on
 * stdout. Kept free of Remotion imports so it can be tested on its own.
 */
import { isAbsolute } from 'node:path'

import {
  DEFAULT_DURATION_SECONDS,
  DEFAULT_FORMAT,
  DEFAULT_FPS,
  FORMATS,
  FRAME_RATES,
  MAX_DURATION_SECONDS,
  MIN_DURATION_SECONDS,
  type FormatId,
  type VideoConfig,
} from './formats.ts'

export * from './formats.ts'

export const COMPOSITIONS = ['BrandReel', 'TitleCard', 'LowerThird'] as const
export type CompositionId = (typeof COMPOSITIONS)[number]

export const TITLE_MAX_LENGTH = 60
export const SUBTITLE_MAX_LENGTH = 120
export const SLOGAN_MAX_LENGTH = 60
export const TEXT_MAX_LENGTH = 200
export const NAME_MAX_LENGTH = 60
export const ROLE_MAX_LENGTH = 80
export const CAPTION_MAX_LENGTH = 120
export const MAX_CAPTIONS = 200
// Same rule as the backend's asset names, limited to image types.
const AUDIO_NAME = /^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*\.(mp3|wav|m4a|flac)$/i
export const MAX_FADE_SECONDS = 5
const LOGO_NAME = /^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*\.(png|svg|jpe?g|webp)$/i

export const COLOR_NAMES = ['background', 'surface', 'primary', 'accent', 'text', 'muted'] as const
export type BrandColors = Record<(typeof COLOR_NAMES)[number], string>
const HEX_COLOR = /^#[0-9A-Fa-f]{6}$/

export const EXIT_OK = 0
export const EXIT_RENDER_FAILED = 1
export const EXIT_INVALID_REQUEST = 2
export const EXIT_CANCELLED = 3

export type BrandReelText = { title: string; subtitle: string; slogan: string }
export type TitleCardText = { title: string; text: string }
export type LowerThirdText = { name: string; role: string }

export type Caption = { start: number; end: number; text: string }

export type Music = { file: string; volume: number; fadeSeconds: number }

/** Shown over, or played with, every template. */
export type Overlay = {
  /** A file in publicDir, or null for no logo. */
  logo: string | null
  captions: Caption[]
  /** A track in publicDir, or null for silence. */
  music: Music | null
}

type TemplateProps<Text> = Text & Overlay & { colors: BrandColors }

export type RenderRequest = {
  /** A video, or a PNG of one frame for previews. */
  mode: 'video' | 'still'
  /** The frame a still shows; null for videos. */
  frame: number | null
  output: string
  /** A folder with the files the props name, copied into the bundle. */
  publicDir: string | null
  format: FormatId
  fps: number
  durationSeconds: number
} & (
  | { composition: 'BrandReel'; props: TemplateProps<BrandReelText> }
  | { composition: 'TitleCard'; props: TemplateProps<TitleCardText> }
  | { composition: 'LowerThird'; props: TemplateProps<LowerThirdText> }
)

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
  // Count characters (code points) as the backend does, so an emoji counts once.
  const length = [...text].length
  if (length < min || length > max) {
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

function rejectUnknown(value: Record<string, unknown>, allowed: readonly string[], label: string) {
  const extra = Object.keys(value).filter((key) => !allowed.includes(key))
  if (extra.length > 0) {
    throw new InvalidRequest(`Unknown ${label}: ${extra.join(', ')}.`)
  }
}

const TEMPLATE_TEXT = {
  BrandReel: (props: Record<string, unknown>): BrandReelText => ({
    title: boundedText(props.title, 'title', 1, TITLE_MAX_LENGTH),
    subtitle: boundedText(props.subtitle, 'subtitle', 0, SUBTITLE_MAX_LENGTH),
    slogan: boundedText(props.slogan, 'slogan', 1, SLOGAN_MAX_LENGTH),
  }),
  TitleCard: (props: Record<string, unknown>): TitleCardText => ({
    title: boundedText(props.title, 'title', 1, TITLE_MAX_LENGTH),
    text: boundedText(props.text, 'text', 0, TEXT_MAX_LENGTH),
  }),
  LowerThird: (props: Record<string, unknown>): LowerThirdText => ({
    name: boundedText(props.name, 'name', 1, NAME_MAX_LENGTH),
    role: boundedText(props.role, 'role', 0, ROLE_MAX_LENGTH),
  }),
} as const

const TEMPLATE_FIELDS: Record<CompositionId, readonly string[]> = {
  BrandReel: ['title', 'subtitle', 'slogan'],
  TitleCard: ['title', 'text'],
  LowerThird: ['name', 'role'],
}

function parseFormat(value: unknown): FormatId {
  if (value === undefined) {
    return DEFAULT_FORMAT
  }
  if (typeof value !== 'string' || !Object.hasOwn(FORMATS, value)) {
    throw new InvalidRequest(`format must be one of ${Object.keys(FORMATS).join(', ')}.`)
  }
  return value as FormatId
}

function parseFps(value: unknown): number {
  if (value === undefined) {
    return DEFAULT_FPS
  }
  if (!(FRAME_RATES as readonly unknown[]).includes(value)) {
    throw new InvalidRequest(`fps must be one of ${FRAME_RATES.join(', ')}.`)
  }
  return value as number
}

function parseDuration(value: unknown): number {
  if (value === undefined) {
    return DEFAULT_DURATION_SECONDS
  }
  if (
    !Number.isInteger(value) ||
    (value as number) < MIN_DURATION_SECONDS ||
    (value as number) > MAX_DURATION_SECONDS
  ) {
    throw new InvalidRequest(
      `durationSeconds must be a whole number from ${MIN_DURATION_SECONDS} to ${MAX_DURATION_SECONDS}.`,
    )
  }
  return value as number
}

function parseLogo(value: unknown, publicDir: string | null): string | null {
  if (value === undefined || value === null) {
    return null
  }
  if (typeof value !== 'string' || value.length > 100 || !LOGO_NAME.test(value)) {
    throw new InvalidRequest('logo must be a file name of a PNG, SVG, JPEG or WebP image.')
  }
  if (publicDir === null) {
    throw new InvalidRequest('logo needs publicDir.')
  }
  return value
}

function boundedNumber(value: unknown, field: string, min: number, max: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max) {
    throw new InvalidRequest(`${field} must be from ${min} to ${max}.`)
  }
  return value
}

function parseMusic(value: unknown, publicDir: string | null): Music | null {
  if (value === undefined || value === null) {
    return null
  }
  if (!isRecord(value)) {
    throw new InvalidRequest('music must be an object.')
  }
  rejectUnknown(value, ['file', 'volume', 'fadeSeconds'], 'music fields')
  const { file } = value
  if (typeof file !== 'string' || file.length > 100 || !AUDIO_NAME.test(file)) {
    throw new InvalidRequest('music.file must be a file name of an MP3, WAV, M4A or FLAC file.')
  }
  if (publicDir === null) {
    throw new InvalidRequest('music needs publicDir.')
  }
  return {
    file,
    volume: boundedNumber(value.volume, 'music.volume', 0, 1),
    fadeSeconds: boundedNumber(value.fadeSeconds, 'music.fadeSeconds', 0, MAX_FADE_SECONDS),
  }
}

function parseCaptions(value: unknown, durationSeconds: number): Caption[] {
  if (value === undefined) {
    return []
  }
  if (!Array.isArray(value)) {
    throw new InvalidRequest('captions must be a list.')
  }
  if (value.length > MAX_CAPTIONS) {
    throw new InvalidRequest(`Use at most ${MAX_CAPTIONS} captions.`)
  }
  return value.map((item: unknown, index): Caption => {
    const label = `captions[${index}]`
    if (!isRecord(item)) {
      throw new InvalidRequest(`${label} must be an object.`)
    }
    rejectUnknown(item, ['start', 'end', 'text'], 'caption fields')
    const { start, end } = item
    if (typeof start !== 'number' || !Number.isFinite(start) || start < 0) {
      throw new InvalidRequest(`${label}.start must be a number of seconds from 0.`)
    }
    if (typeof end !== 'number' || !Number.isFinite(end) || end <= start) {
      throw new InvalidRequest(`${label} must end after it starts.`)
    }
    if (end > durationSeconds) {
      throw new InvalidRequest(`${label} must end by ${durationSeconds} s.`)
    }
    const previous = value[index - 1] as Caption | undefined
    if (previous !== undefined && start < previous.end) {
      throw new InvalidRequest(`${label} must start after captions[${index - 1}] ends.`)
    }
    return { start, end, text: boundedText(item.text, `${label}.text`, 1, CAPTION_MAX_LENGTH) }
  })
}

function parseFrame(value: unknown, mode: 'video' | 'still', totalFrames: number): number | null {
  if (mode === 'video') {
    if (value !== undefined && value !== null) {
      throw new InvalidRequest('frame is only for still previews.')
    }
    return null
  }
  if (!Number.isInteger(value) || (value as number) < 0 || (value as number) >= totalFrames) {
    throw new InvalidRequest(`frame must be a whole number from 0 to ${totalFrames - 1}.`)
  }
  return value as number
}

function parsePublicDir(value: unknown): string | null {
  if (value === undefined || value === null) {
    return null
  }
  if (typeof value !== 'string' || !isAbsolute(value)) {
    throw new InvalidRequest('publicDir must be an absolute path.')
  }
  return value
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
  rejectUnknown(
    data,
    [
      'mode',
      'frame',
      'composition',
      'output',
      'publicDir',
      'format',
      'fps',
      'durationSeconds',
      'props',
    ],
    'fields',
  )
  const { composition, output, props } = data
  if (!COMPOSITIONS.includes(composition as CompositionId)) {
    throw new InvalidRequest('Unknown composition.')
  }
  const template = composition as CompositionId
  const mode = data.mode ?? 'video'
  if (mode !== 'video' && mode !== 'still') {
    throw new InvalidRequest('mode must be video or still.')
  }
  const extension = mode === 'video' ? '.mp4' : '.png'
  if (typeof output !== 'string' || !isAbsolute(output) || !output.endsWith(extension)) {
    throw new InvalidRequest(
      `output must be an absolute path to ${mode === 'video' ? 'an' : 'a'} ${extension} file.`,
    )
  }
  const format = parseFormat(data.format)
  const fps = parseFps(data.fps)
  const durationSeconds = parseDuration(data.durationSeconds)
  const frame = parseFrame(data.frame, mode, durationSeconds * fps)
  const publicDir = parsePublicDir(data.publicDir)
  if (!isRecord(props)) {
    throw new InvalidRequest('props must be an object.')
  }
  rejectUnknown(
    props,
    [...TEMPLATE_FIELDS[template], 'colors', 'logo', 'captions', 'music'],
    'props',
  )
  const text = TEMPLATE_TEXT[template](props)
  return {
    mode,
    frame,
    composition: template,
    output,
    publicDir,
    format,
    fps,
    durationSeconds,
    props: {
      ...text,
      colors: parseColors(props.colors),
      logo: parseLogo(props.logo, publicDir),
      captions: parseCaptions(props.captions, durationSeconds),
      music: parseMusic(props.music, publicDir),
    },
  } as RenderRequest
}

/** The size, frame rate and length the composition is rendered with. */
export function videoConfig(request: RenderRequest): VideoConfig {
  return {
    ...FORMATS[request.format],
    fps: request.fps,
    durationInFrames: request.durationSeconds * request.fps,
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
