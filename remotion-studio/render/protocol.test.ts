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
    mode: 'video',
    frame: null,
    publicDir: null,
    format: '9x16',
    fps: 30,
    durationSeconds: 15,
    props: {
      title: 'Aldisco',
      subtitle: 'Vinyl culture',
      slogan: 'Lo viejo sí funciona.',
      colors,
      logo: null,
      captions: [],
      music: null,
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
    logo: null,
    captions: [],
    music: null,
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
    logo: null,
    captions: [],
    music: null,
  })
})

test('parseRequest accepts a logo from the public folder and captions', () => {
  const request = parseRequest(
    JSON.stringify({
      ...valid,
      publicDir: '/tmp/public',
      props: {
        ...valid.props,
        logo: 'Logo_main.v2.png',
        captions: [
          { start: 0, end: 1.5, text: ' Hola ' },
          { start: 2, end: 4, text: 'Dos\nlíneas' },
        ],
      },
    }),
  )
  assert.equal(request.publicDir, '/tmp/public')
  assert.equal(request.props.logo, 'Logo_main.v2.png')
  assert.deepEqual(request.props.captions, [
    { start: 0, end: 1.5, text: 'Hola' },
    { start: 2, end: 4, text: 'Dos\nlíneas' },
  ])
  const plain = parseRequest(JSON.stringify(valid))
  assert.equal(plain.publicDir, null)
  assert.equal(plain.props.logo, null)
  assert.deepEqual(plain.props.captions, [])
})

test('parseRequest rejects invalid logos and captions', () => {
  const withProps = (props: object, extra: object = { publicDir: '/tmp/public' }) =>
    JSON.stringify({ ...valid, ...extra, props: { ...valid.props, ...props } })
  const caption = { start: 0, end: 1, text: 'Hi' }
  const cases: [string, RegExp][] = [
    [withProps({ logo: 'logo.png' }, {}), /logo needs publicDir/],
    [withProps({}, { publicDir: 'relative' }), /publicDir must be an absolute path/],
    [withProps({ logo: '../logo.png' }), /logo must be a file name/],
    [withProps({ logo: 'logo.gif' }), /logo must be a file name/],
    [withProps({ captions: 'x' }), /captions must be a list/],
    [withProps({ captions: [{ ...caption, extra: 1 }] }), /Unknown caption fields: extra/],
    [withProps({ captions: [{ ...caption, end: 0 }] }), /captions\[0\] must end after it starts/],
    [withProps({ captions: [{ ...caption, start: -1 }] }), /captions\[0\].start must be/],
    [withProps({ captions: [{ ...caption, end: 16 }] }), /captions\[0\] must end by 15 s/],
    [withProps({ captions: [{ ...caption, text: ' ' }] }), /captions\[0\].text must have/],
    [
      withProps({ captions: [caption, { start: 0.5, end: 2, text: 'B' }] }),
      /captions\[1\] must start after captions\[0\] ends/,
    ],
    [withProps({ captions: Array(201).fill(caption) }), /at most 200 captions/],
  ]
  for (const [raw, message] of cases) {
    assert.throws(() => parseRequest(raw), (error: unknown) => {
      assert.ok(error instanceof InvalidRequest)
      assert.match(error.message, message)
      return true
    })
  }
})

test('parseRequest accepts a music track from the public folder', () => {
  const request = parseRequest(
    JSON.stringify({
      ...valid,
      publicDir: '/tmp/public',
      props: { ...valid.props, music: { file: 'music.wav', volume: 0.5, fadeSeconds: 2 } },
    }),
  )
  assert.deepEqual(request.props.music, { file: 'music.wav', volume: 0.5, fadeSeconds: 2 })
  assert.equal(parseRequest(JSON.stringify(valid)).props.music, null)
})

test('parseRequest rejects invalid music', () => {
  const music = { file: 'music.wav', volume: 0.5, fadeSeconds: 2 }
  const withMusic = (value: unknown, extra: object = { publicDir: '/tmp/public' }) =>
    JSON.stringify({ ...valid, ...extra, props: { ...valid.props, music: value } })
  const cases: [string, RegExp][] = [
    [withMusic(music, {}), /music needs publicDir/],
    [withMusic({ ...music, file: '../a.wav' }), /music.file must be a file name/],
    [withMusic({ ...music, file: 'a.png' }), /music.file must be a file name/],
    [withMusic({ ...music, volume: 1.5 }), /music.volume must be from 0 to 1/],
    [withMusic({ ...music, fadeSeconds: 6 }), /music.fadeSeconds must be from 0 to 5/],
    [withMusic({ ...music, loop: true }), /Unknown music fields: loop/],
    [withMusic('music.wav'), /music must be an object/],
  ]
  for (const [raw, message] of cases) {
    assert.throws(() => parseRequest(raw), (error: unknown) => {
      assert.ok(error instanceof InvalidRequest)
      assert.match(error.message, message)
      return true
    })
  }
})

test('parseRequest accepts a still preview of one frame', () => {
  const request = parseRequest(
    JSON.stringify({ ...valid, mode: 'still', output: '/tmp/out/frame.png', frame: 89 }),
  )
  assert.equal(request.mode, 'still')
  assert.equal(request.frame, 89)
  const video = parseRequest(JSON.stringify(valid))
  assert.equal(video.mode, 'video')
  assert.equal(video.frame, null)
})

test('parseRequest rejects invalid still previews', () => {
  const still = { ...valid, mode: 'still', output: '/tmp/out/frame.png', frame: 0 }
  const cases: [unknown, RegExp][] = [
    [{ ...valid, mode: 'gif' }, /mode must be video or still/],
    [{ ...still, output: '/tmp/out/frame.mp4' }, /absolute path to a \.png file/],
    [{ ...valid, output: '/tmp/out/frame.png' }, /absolute path to an \.mp4 file/],
    [{ ...still, frame: 450 }, /frame must be a whole number from 0 to 449/],
    [{ ...still, frame: 1.5 }, /frame must be a whole number/],
    [{ ...valid, frame: 3 }, /frame is only for still previews/],
  ]
  for (const [input, message] of cases) {
    assert.throws(() => parseRequest(JSON.stringify(input)), (error: unknown) => {
      assert.ok(error instanceof InvalidRequest)
      assert.match(error.message, message)
      return true
    })
  }
})

test('text limits count characters like the backend, not UTF-16 units', () => {
  const emoji = '\u{1F600}'
  const request = parseRequest(
    JSON.stringify({
      ...valid,
      props: {
        ...valid.props,
        title: emoji.repeat(TITLE_MAX_LENGTH),
        captions: [{ start: 0, end: 1, text: emoji.repeat(120) }],
      },
    }),
  )
  assert.ok(request.composition === 'BrandReel')
  assert.equal([...request.props.title].length, TITLE_MAX_LENGTH)
  assert.throws(
    () =>
      parseRequest(
        JSON.stringify({
          ...valid,
          props: { ...valid.props, title: emoji.repeat(TITLE_MAX_LENGTH + 1) },
        }),
      ),
    /title must have 1 to 60 characters/,
  )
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
