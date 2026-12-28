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

export type LowerThirdProps = WithVideo &
  Partial<OverlayProps> & {
    name: string
    role: string
    colors: BrandColors
  }

/** A name and role that slide in near the bottom over the brand background. */
export function LowerThird({
  name,
  role,
  colors,
  logo = null,
  captions = [],
  music = null,
}: LowerThirdProps) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()
  const scale = useShortSideScale()

  const barIn = spring({ frame: frame - 10, fps, config: { damping: 200 } })
  const nameIn = spring({ frame: frame - 20, fps, config: { damping: 18 } })
  const roleOpacity = interpolate(frame, [30, 50], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  })
  const out = interpolate(frame, [durationInFrames - 20, durationInFrames - 5], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.in(Easing.quad),
  })

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 70% 30%, ${colors.surface} 0%, ${colors.background} 70%)`,
        fontFamily: FONT,
        justifyContent: 'flex-end',
        alignItems: 'flex-start',
        padding: `0 ${80 * scale}px ${220 * scale}px`,
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'stretch',
          opacity: out,
          transform: `translateX(${(1 - barIn) * -120 * scale}px)`,
        }}
      >
        <div
          style={{
            width: 14 * scale,
            borderRadius: 7 * scale,
            background: colors.accent,
            transform: `scaleY(${barIn})`,
          }}
        />
        <div
          style={{
            marginLeft: 32 * scale,
            padding: `${24 * scale}px ${40 * scale}px`,
            background: `${colors.surface}E6`,
            borderRadius: 16 * scale,
          }}
        >
          <div
            style={{
              fontSize: 76 * scale,
              fontWeight: 800,
              color: colors.text,
              opacity: nameIn,
              transform: `translateY(${(1 - nameIn) * 30 * scale}px)`,
            }}
          >
            {name}
          </div>
          {role ? (
            <div
              style={{
                marginTop: 8 * scale,
                fontSize: 44 * scale,
                color: colors.muted,
                opacity: roleOpacity,
              }}
            >
              {role}
            </div>
          ) : null}
        </div>
      </div>
      <Overlay
        logo={logo}
        captions={captions}
        music={music}
        colors={colors}
        logoPosition="top-right"
      />
    </AbsoluteFill>
  )
}
