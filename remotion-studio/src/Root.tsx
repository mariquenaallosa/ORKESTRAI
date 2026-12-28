import { Composition } from 'remotion'

import {
  DEFAULT_DURATION_SECONDS,
  DEFAULT_FPS,
  DEFAULT_FORMAT,
  FORMATS,
} from '../render/formats.ts'
import type { BrandColors } from '../render/protocol.ts'
import { BrandReel, type BrandReelProps } from './compositions/BrandReel.tsx'
import { LowerThird, type LowerThirdProps } from './compositions/LowerThird.tsx'
import { TitleCard, type TitleCardProps } from './compositions/TitleCard.tsx'
import type { WithVideo } from './lib/video.ts'

// Studio preview only. Renders always receive the brand of the client's
// profile from the backend.
const colors: BrandColors = {
  background: '#10141D',
  surface: '#1A2230',
  primary: '#8798FF',
  accent: '#61DAFB',
  text: '#E8EDF5',
  muted: '#94A3B8',
}

const defaultVideo = {
  ...FORMATS[DEFAULT_FORMAT],
  fps: DEFAULT_FPS,
  durationInFrames: DEFAULT_DURATION_SECONDS * DEFAULT_FPS,
}

// The adapter sends the requested format in `video`; the Studio uses the default.
function fromVideo({ props }: { props: WithVideo }) {
  return props.video ?? defaultVideo
}

export function RemotionRoot() {
  return (
    <>
      <Composition
        id="BrandReel"
        component={BrandReel}
        {...defaultVideo}
        calculateMetadata={fromVideo}
        defaultProps={
          {
            title: 'Brand reel',
            subtitle: 'Preview with placeholder colors',
            slogan: 'Slogan',
            colors,
          } satisfies BrandReelProps
        }
      />
      <Composition
        id="TitleCard"
        component={TitleCard}
        {...defaultVideo}
        calculateMetadata={fromVideo}
        defaultProps={
          {
            title: 'Title card',
            text: 'Preview with placeholder colors',
            colors,
          } satisfies TitleCardProps
        }
      />
      <Composition
        id="LowerThird"
        component={LowerThird}
        {...defaultVideo}
        calculateMetadata={fromVideo}
        defaultProps={{ name: 'Name', role: 'Role', colors } satisfies LowerThirdProps}
      />
    </>
  )
}
