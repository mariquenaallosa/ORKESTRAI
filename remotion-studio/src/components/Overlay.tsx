import {
  AbsoluteFill,
  Html5Audio,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

import type { BrandColors, Caption, Music } from '../../render/protocol.ts'
import { FONT, useShortSideScale } from '../lib/video.ts'

type OverlayProps = {
  logo: string | null
  captions: Caption[]
  music?: Music | null
  colors: BrandColors
  /** Where the logo sits; templates keep it clear of their own content. */
  logoPosition?: 'top' | 'top-right'
  /** Logo size relative to its 1080 px design; the frame's short side by default. */
  logoScale?: number
  /** Distance from the top for captions, in pixels; they sit at the bottom otherwise. */
  captionsTop?: number
}

/** The client's logo and burned-in captions, drawn over any template. */
export function Overlay({
  logo,
  captions,
  music = null,
  colors,
  logoPosition = 'top',
  logoScale,
  captionsTop,
}: OverlayProps) {
  return (
    <>
      {music ? <Soundtrack music={music} /> : null}
      {logo ? <Logo file={logo} position={logoPosition} scale={logoScale} /> : null}
      {captions.length > 0 ? (
        <Captions captions={captions} colors={colors} top={captionsTop} />
      ) : null}
    </>
  )
}

/** Plays the track at its volume, fading it in and out. */
function Soundtrack({ music }: { music: Music }) {
  const { fps, durationInFrames } = useVideoConfig()
  const fade = Math.min(music.fadeSeconds * fps, durationInFrames / 2)
  const volume = (frame: number) =>
    fade === 0
      ? music.volume
      : music.volume *
        interpolate(frame, [0, fade, durationInFrames - fade, durationInFrames], [0, 1, 1, 0], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        })
  return <Html5Audio src={staticFile(music.file)} volume={volume} />
}

/** Fades and scales the logo in. The image itself is shown unaltered. */
function Logo({
  file,
  position,
  scale: requestedScale,
}: {
  file: string
  position: 'top' | 'top-right'
  scale?: number
}) {
  const frame = useCurrentFrame()
  const { fps, durationInFrames } = useVideoConfig()
  const shortSide = useShortSideScale()
  const scale = requestedScale ?? shortSide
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
