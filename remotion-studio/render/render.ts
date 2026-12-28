/**
 * Render one composition to MP4, or one frame of it to PNG for a preview.
 *
 * Reads a JSON request on stdin and writes JSON Lines events on stdout. Logs
 * from Remotion go to stderr so they never mix with the events. SIGTERM or
 * SIGINT cancels the render.
 */
import { mkdir } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { bundle } from '@remotion/bundler'
import {
  ensureBrowser,
  makeCancelSignal,
  renderMedia,
  renderStill,
  selectComposition,
} from '@remotion/renderer'

import {
  EXIT_CANCELLED,
  EXIT_INVALID_REQUEST,
  EXIT_OK,
  EXIT_RENDER_FAILED,
  InvalidRequest,
  ProgressThrottle,
  formatEvent,
  parseRequest,
  videoConfig,
  type RenderEvent,
} from './protocol.ts'

const ENTRY_POINT = resolve(dirname(fileURLToPath(import.meta.url)), '../src/index.ts')

// Keep stdout for events only.
console.log = console.error
console.info = console.error

function emit(event: RenderEvent): void {
  process.stdout.write(formatEvent(event))
}

async function readStdin(): Promise<string> {
  const chunks: Buffer[] = []
  for await (const chunk of process.stdin) {
    chunks.push(chunk as Buffer)
  }
  return Buffer.concat(chunks).toString('utf8')
}

async function main(): Promise<number> {
  let request
  try {
    request = parseRequest(await readStdin())
  } catch (error) {
    if (error instanceof InvalidRequest) {
      emit({ type: 'error', message: error.message })
      return EXIT_INVALID_REQUEST
    }
    throw error
  }

  const { cancelSignal, cancel } = makeCancelSignal()
  let cancelled = false
  const onSignal = () => {
    cancelled = true
    cancel()
  }
  process.once('SIGTERM', onSignal)
  process.once('SIGINT', onSignal)

  try {
    emit({ type: 'stage', stage: 'browser' })
    await ensureBrowser({ logLevel: 'error' })
    if (cancelled) {
      emit({ type: 'cancelled' })
      return EXIT_CANCELLED
    }

    emit({ type: 'stage', stage: 'bundling' })
    const serveUrl = await bundle({ entryPoint: ENTRY_POINT, publicDir: request.publicDir })
    if (cancelled) {
      emit({ type: 'cancelled' })
      return EXIT_CANCELLED
    }

    // The composition reads its size, frame rate and length from `video`.
    const inputProps = { ...request.props, video: videoConfig(request) }
    const composition = await selectComposition({
      serveUrl,
      id: request.composition,
      inputProps,
      logLevel: 'error',
    })

    emit({ type: 'stage', stage: 'rendering' })
    await mkdir(dirname(request.output), { recursive: true })
    if (request.mode === 'still') {
      await renderStill({
        composition,
        serveUrl,
        output: request.output,
        frame: request.frame ?? 0,
        imageFormat: 'png',
        inputProps,
        overwrite: false,
        cancelSignal,
        logLevel: 'error',
      })
      emit({ type: 'completed', output: request.output })
      return EXIT_OK
    }
    const throttle = new ProgressThrottle()
    // No licenseKey is passed: Remotion then sends no usage event over the
    // network and only logs a warning, which logLevel "error" hides.
    await renderMedia({
      composition,
      serveUrl,
      codec: 'h264',
      outputLocation: request.output,
      inputProps,
      overwrite: false,
      cancelSignal,
      logLevel: 'error',
      onProgress: ({ progress, renderedFrames, encodedFrames }) => {
        if (throttle.shouldEmit(progress)) {
          emit({
            type: 'progress',
            progress,
            renderedFrames,
            encodedFrames,
            totalFrames: composition.durationInFrames,
          })
        }
      },
    })
    emit({ type: 'completed', output: request.output })
    return EXIT_OK
  } catch (error) {
    if (cancelled) {
      emit({ type: 'cancelled' })
      return EXIT_CANCELLED
    }
    const message = error instanceof Error ? error.message : String(error)
    console.error(error)
    emit({ type: 'error', message: message.slice(0, 500) })
    return EXIT_RENDER_FAILED
  }
}

process.exitCode = await main()
