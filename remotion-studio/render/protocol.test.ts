import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  InvalidRequest,
  ProgressThrottle,
  TITLE_MAX_LENGTH,
  formatEvent,
  parseRequest,
  videoConfig,
} from './protocol.ts'

const colors = {
  background: '#10141D',
  surface: '#1A2230',
  primary: '#8798FF',
  accent: '#61DAFB',
  text: '#E8EDF5',
  muted: '#94A3B8',
}

const valid = {
  composition: 'BrandReel',
  output: '/tmp/out/reel.mp4',
  props: {
    title: '  Aldisco  ',
    subtitle: 'Vinyl culture',
    slogan: ' Lo viejo sí funciona. ',
    colors,
  },
}

test('parseRequest accepts a valid request and trims the text', () => {
  assert.deepEqual(parseRequest(JSON.stringify(valid)), {
    ...valid,
    format: '9x16',
    fps: 30,
    durationSeconds: 15,
    props: {
      title: 'Aldisco',
      subtitle: 'Vinyl culture',
      slogan: 'Lo viejo sí funciona.',
      colors,
    },
  })
})

test('a request without format keeps the original 1080x1920, 30 fps, 15 s reel', () => {
  assert.deepEqual(videoConfig(parseRequest(JSON.stringify(valid))), {
    width: 1080,
    height: 1920,
    fps: 30,
    durationInFrames: 450,
  })
})

test('parseRequest accepts every format, frame rate and duration within limits', () => {
  const sizes = {
    '9x16': [1080, 1920],
    '4x5': [1080, 1350],
    '1x1': [1080, 1080],
    '16x9': [1920, 1080],
  }
  for (const [format, [width, height]] of Object.entries(sizes)) {
    const request = parseRequest(JSON.stringify({ ...valid, format, fps: 25, durationSeconds: 6 }))
    assert.deepEqual(videoConfig(request), { width, height, fps: 25, durationInFrames: 150 })
  }
})

test('parseRequest accepts the TitleCard and LowerThird templates', () => {
  const titleCard = {
    composition: 'TitleCard',
    output: '/tmp/out/card.mp4',
    props: { title: ' Aldisco ', text: 'Discos usados', colors },
  }
  assert.deepEqual(parseRequest(JSON.stringify(titleCard)).props, {
    title: 'Aldisco',
    text: 'Discos usados',
    colors,
  })
  const lowerThird = {
    composition: 'LowerThird',
    output: '/tmp/out/lower.mp4',
    props: { name: 'Ana', role: '', colors },
  }
  assert.deepEqual(parseRequest(JSON.stringify(lowerThird)).props, {
    name: 'Ana',
    role: '',
    colors,
  })
})

test('parseRequest rejects invalid requests', () => {
  const cases: [unknown, RegExp][] = [
    ['not json', /not valid JSON/],
    [[], /JSON object/],
    [{ ...valid, extra: 1 }, /Unknown fields: extra/],
    [{ ...valid, composition: 'Other' }, /Unknown composition/],
    [{ ...valid, output: 'relative/reel.mp4' }, /absolute path/],
    [{ ...valid, output: '/tmp/reel.mov' }, /\.mp4/],
    [{ ...valid, props: { ...valid.props, color: 'red' } }, /Unknown props: color/],
    [{ ...valid, format: '2x1' }, /format must be one of 9x16, 4x5, 1x1, 16x9/],
    [{ ...valid, fps: 60 }, /fps must be one of 24, 25, 30/],
    [{ ...valid, durationSeconds: 4 }, /durationSeconds must be a whole number from 5 to 60/],
    [{ ...valid, durationSeconds: 61 }, /durationSeconds must be a whole number/],
    [{ ...valid, durationSeconds: 7.5 }, /durationSeconds must be a whole number/],
    [{ ...valid, composition: 'TitleCard' }, /Unknown props: subtitle, slogan/],
    [
      { ...valid, composition: 'LowerThird', props: { name: ' ', role: '', colors } },
      /name must have 1 to 60/,
    ],
    [
      { ...valid, composition: 'TitleCard', props: { title: 'A', text: 'x'.repeat(201), colors } },
      /text must have 0 to 200/,
    ],
    [{ ...valid, props: { ...valid.props, title: ' ' } }, /title must have/],
    [
      { ...valid, props: { ...valid.props, title: 'x'.repeat(TITLE_MAX_LENGTH + 1) } },
      /title must have/,
    ],
    [{ ...valid, props: { ...valid.props, subtitle: 3 } }, /subtitle must be a string/],
    [{ ...valid, props: { ...valid.props, slogan: '' } }, /slogan must have/],
    [{ ...valid, props: { ...valid.props, colors: undefined } }, /colors must be an object/],
    [
      { ...valid, props: { ...valid.props, colors: { ...colors, text: 'red' } } },
      /colors.text must be a hex color/,
    ],
    [
      { ...valid, props: { ...valid.props, colors: { ...colors, extra: '#000000' } } },
      /Unknown colors: extra/,
    ],
    [
      { ...valid, props: { ...valid.props, colors: { ...colors, muted: undefined } } },
      /colors.muted must be a hex color/,
    ],
  ]
  for (const [input, message] of cases) {
    const raw = typeof input === 'string' ? input : JSON.stringify(input)
    assert.throws(() => parseRequest(raw), (error: unknown) => {
      assert.ok(error instanceof InvalidRequest)
      assert.match(error.message, message)
      return true
    })
  }
})

test('ProgressThrottle emits once per whole percentage', () => {
  const throttle = new ProgressThrottle()
  const emitted = [0, 0.004, 0.01, 0.015, 0.5, 0.49, 1].filter((value) =>
    throttle.shouldEmit(value),
  )
  assert.deepEqual(emitted, [0, 0.01, 0.5, 1])
})

test('formatEvent writes one JSON line', () => {
  assert.equal(
    formatEvent({ type: 'completed', output: '/tmp/reel.mp4' }),
    '{"type":"completed","output":"/tmp/reel.mp4"}\n',
  )
})
