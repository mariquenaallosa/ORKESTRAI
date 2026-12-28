import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  InvalidRequest,
  ProgressThrottle,
  TITLE_MAX_LENGTH,
  formatEvent,
  parseRequest,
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
    props: {
      title: 'Aldisco',
      subtitle: 'Vinyl culture',
      slogan: 'Lo viejo sí funciona.',
      colors,
    },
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
