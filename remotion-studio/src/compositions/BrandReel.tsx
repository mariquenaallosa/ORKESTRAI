import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

import type { BrandColors } from '../../render/protocol.ts'
import { Vinyl } from '../components/Vinyl.tsx'
import { FONT, useDesignScale, type WithVideo } from '../lib/video.ts'

export const REEL_WIDTH = 1080
export const REEL_HEIGHT = 1920
export const REEL_FPS = 30
export const REEL_DURATION_IN_FRAMES = 15 * REEL_FPS
/** The brand comes from the client's profile; nothing here is client specific. */
export type BrandReelProps = WithVideo & {
  title: string
  subtitle: string
  slogan: string
  colors: BrandColors
}

export function BrandReel({ title, subtitle, slogan, colors }: BrandReelProps) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()
  const scale = useDesignScale()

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
        background: `radial-gradient(circle at 50% 35%, ${colors.surface} 0%, ${colors.background} 70%)`,
        fontFamily: FONT,
        color: colors.text,
        opacity: fadeOut,
      }}
    >
      <AbsoluteFill
        style={{
          justifyContent: 'flex-start',
          alignItems: 'center',
          paddingTop: 260 * scale,
        }}
      >
        <div style={{ transform: `scale(${vinylIn})` }}>
          <Vinyl size={720 * scale} rotation={(frame / fps) * 200} colors={colors} />
        </div>
      </AbsoluteFill>

      <AbsoluteFill
        style={{
          justifyContent: 'flex-end',
          alignItems: 'center',
          padding: `0 ${90 * scale}px ${360 * scale}px`,
          textAlign: 'center',
        }}
      >
        <h1
          style={{
            margin: 0,
            fontSize: 128 * scale,
            fontWeight: 800,
            letterSpacing: -2 * scale,
            lineHeight: 1.05,
            transform: `translateY(${(1 - titleIn) * 80 * scale}px)`,
            opacity: titleIn,
          }}
        >
          {title}
        </h1>
        <p
          style={{
            margin: `${36 * scale}px 0 0`,
            fontSize: 52 * scale,
            lineHeight: 1.25,
            color: colors.muted,
            opacity: subtitleOpacity,
          }}
        >
          {subtitle}
        </p>
      </AbsoluteFill>

      <AbsoluteFill
        style={{ justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 150 * scale }}
      >
        <p
          style={{
            margin: 0,
            fontSize: 60 * scale,
            fontWeight: 700,
            color: colors.accent,
            opacity: frame >= sloganStart ? sloganIn : 0,
            transform: `scale(${0.9 + 0.1 * sloganIn})`,
          }}
        >
          {slogan}
        </p>
      </AbsoluteFill>
    </AbsoluteFill>
  )
}
