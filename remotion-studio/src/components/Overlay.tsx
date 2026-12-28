import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

import type { BrandColors, Caption } from '../../render/protocol.ts'
import { FONT, useShortSideScale } from '../lib/video.ts'

type OverlayProps = {
  logo: string | null
  captions: Caption[]
  colors: BrandColors
  /** Where the logo sits; templates keep it clear of their own content. */
  logoPosition?: 'top' | 'top-right'
  /** Distance from the top for captions, in pixels; they sit at the bottom otherwise. */
  captionsTop?: number
}

/** The client's logo and burned-in captions, drawn over any template. */
export function Overlay({
  logo,
  captions,
  colors,
  logoPosition = 'top',
  captionsTop,
}: OverlayProps) {
  return (
    <>
      {logo ? <Logo file={logo} position={logoPosition} /> : null}
      {captions.length > 0 ? (
        <Captions captions={captions} colors={colors} top={captionsTop} />
      ) : null}
    </>
  )
}

/** Fades and scales the logo in. The image itself is shown unaltered. */
function Logo({ file, position }: { file: string; position: 'top' | 'top-right' }) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()
  const scale = useShortSideScale()
  const appear = spring({ frame: frame - 5, fps, config: { damping: 200 } })
  const fadeOut = interpolate(frame, [durationInFrames - 15, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  })
  return (
    <AbsoluteFill
      style={{
        justifyContent: 'flex-start',
        alignItems: position === 'top' ? 'center' : 'flex-end',
        padding: 70 * scale,
        pointerEvents: 'none',
      }}
    >
      <Img
        src={staticFile(file)}
        style={{
          maxWidth: 320 * scale,
          maxHeight: 160 * scale,
          objectFit: 'contain',
          opacity: appear * fadeOut,
          transform: `scale(${0.8 + 0.2 * appear})`,
        }}
      />
    </AbsoluteFill>
  )
}

function Captions({
  captions,
  colors,
  top,
}: {
  captions: Caption[]
  colors: BrandColors
  top?: number
}) {
  const frame = useCurrentFrame()
  const { fps } = useVideoConfig()
  const scale = useShortSideScale()
  const seconds = frame / fps
  const current = captions.find((caption) => seconds >= caption.start && seconds < caption.end)
  if (!current) {
    return null
  }
  return (
    <AbsoluteFill
      style={{
        justifyContent: top === undefined ? 'flex-end' : 'flex-start',
        alignItems: 'center',
        paddingTop: top,
        paddingBottom: top === undefined ? 40 * scale : undefined,
        pointerEvents: 'none',
      }}
    >
      <div
        style={{
          maxWidth: '88%',
          padding: `${12 * scale}px ${28 * scale}px`,
          borderRadius: 12 * scale,
          background: `${colors.background}CC`,
          color: colors.text,
          fontFamily: FONT,
          fontSize: 40 * scale,
          fontWeight: 600,
          lineHeight: 1.3,
          textAlign: 'center',
          whiteSpace: 'pre-line',
        }}
      >
        {current.text}
      </div>
    </AbsoluteFill>
  )
}
