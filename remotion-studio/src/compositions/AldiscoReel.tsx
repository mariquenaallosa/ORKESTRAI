import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

import { Vinyl } from '../components/Vinyl.tsx'

export const REEL_WIDTH = 1080
export const REEL_HEIGHT = 1920
export const REEL_FPS = 30
export const REEL_DURATION_IN_FRAMES = 15 * REEL_FPS
/** An approved Aldisco slogan from the master plan. */
export const SLOGAN = 'Lo viejo sí funciona.'

export type AldiscoReelProps = {
  title: string
  subtitle: string
}

const FONT = '"Helvetica Neue", Helvetica, Arial, sans-serif'

export function AldiscoReel({ title, subtitle }: AldiscoReelProps) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()

  const vinylIn = spring({ frame, fps, config: { damping: 200 } })
  const titleIn = spring({ frame: frame - 20, fps, config: { damping: 14 } })
  const subtitleOpacity = interpolate(frame, [45, 70], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  })
  const sloganStart = durationInFrames - 5 * fps
  const sloganIn = spring({ frame: frame - sloganStart, fps, config: { damping: 18 } })
  const fadeOut = interpolate(frame, [durationInFrames - 15, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.in(Easing.quad),
  })

  return (
    <AbsoluteFill
      style={{
        background: 'radial-gradient(circle at 50% 35%, #1A2230 0%, #10141D 70%)',
        fontFamily: FONT,
        color: '#E8EDF5',
        opacity: fadeOut,
      }}
    >
      <AbsoluteFill
        style={{
          justifyContent: 'flex-start',
          alignItems: 'center',
          paddingTop: 260,
        }}
      >
        <div style={{ transform: `scale(${vinylIn})` }}>
          <Vinyl size={720} rotation={(frame / fps) * 200} />
        </div>
      </AbsoluteFill>

      <AbsoluteFill
        style={{
          justifyContent: 'flex-end',
          alignItems: 'center',
          padding: '0 90px 360px',
          textAlign: 'center',
        }}
      >
        <h1
          style={{
            margin: 0,
            fontSize: 128,
            fontWeight: 800,
            letterSpacing: -2,
            lineHeight: 1.05,
            transform: `translateY(${(1 - titleIn) * 80}px)`,
            opacity: titleIn,
          }}
        >
          {title}
        </h1>
        <p
          style={{
            margin: '36px 0 0',
            fontSize: 52,
            lineHeight: 1.25,
            color: '#94A3B8',
            opacity: subtitleOpacity,
          }}
        >
          {subtitle}
        </p>
      </AbsoluteFill>

      <AbsoluteFill
        style={{ justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 150 }}
      >
        <p
          style={{
            margin: 0,
            fontSize: 60,
            fontWeight: 700,
            color: '#61DAFB',
            opacity: frame >= sloganStart ? sloganIn : 0,
            transform: `scale(${0.9 + 0.1 * sloganIn})`,
          }}
        >
          {SLOGAN}
        </p>
      </AbsoluteFill>
    </AbsoluteFill>
  )
}
