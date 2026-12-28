import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

import type { BrandColors, Overlay as OverlayProps } from '../../render/protocol.ts'
import { Overlay } from '../components/Overlay.tsx'
import { FONT, useShortSideScale, type WithVideo } from '../lib/video.ts'

export type TitleCardProps = WithVideo &
  Partial<OverlayProps> & {
    title: string
    text: string
    colors: BrandColors
  }

/** A centered title and text over the brand's colors. */
export function TitleCard({
  title,
  text,
  colors,
  logo = null,
  captions = [],
  music = null,
}: TitleCardProps) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()
  const scale = useShortSideScale()

  const titleIn = spring({ frame: frame - 10, fps, config: { damping: 16 } })
  const lineIn = spring({ frame: frame - 25, fps, config: { damping: 200 } })
  const textOpacity = interpolate(frame, [35, 60], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  })
  const fadeOut = interpolate(frame, [durationInFrames - 15, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.in(Easing.quad),
  })

  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(160deg, ${colors.surface} 0%, ${colors.background} 75%)`,
        fontFamily: FONT,
        color: colors.text,
        justifyContent: 'center',
        alignItems: 'center',
        textAlign: 'center',
        padding: `0 ${100 * scale}px`,
        opacity: fadeOut,
      }}
    >
      <h1
        style={{
          margin: 0,
          fontSize: 120 * scale,
          fontWeight: 800,
          letterSpacing: -2 * scale,
          lineHeight: 1.05,
          opacity: titleIn,
          transform: `translateY(${(1 - titleIn) * 60 * scale}px)`,
        }}
      >
        {title}
      </h1>
      <div
        style={{
          width: 240 * scale,
          height: 10 * scale,
          margin: `${48 * scale}px 0`,
          borderRadius: 5 * scale,
          background: colors.accent,
          transform: `scaleX(${lineIn})`,
        }}
      />
      <p
        style={{
          margin: 0,
          fontSize: 54 * scale,
          lineHeight: 1.3,
          color: colors.muted,
          opacity: textOpacity,
        }}
      >
        {text}
      </p>
      <Overlay logo={logo} captions={captions} music={music} colors={colors} />
    </AbsoluteFill>
  )
}
