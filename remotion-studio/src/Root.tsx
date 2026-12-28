import { Composition } from 'remotion'

import {
  BrandReel,
  REEL_DURATION_IN_FRAMES,
  REEL_FPS,
  REEL_HEIGHT,
  REEL_WIDTH,
  type BrandReelProps,
} from './compositions/BrandReel.tsx'

// Studio preview only. Renders always receive the brand of the client's
// profile from the backend.
const defaultProps: BrandReelProps = {
  title: 'Brand reel',
  subtitle: 'Preview with placeholder colors',
  slogan: 'Slogan',
  colors: {
    background: '#10141D',
    surface: '#1A2230',
    primary: '#8798FF',
    accent: '#61DAFB',
    text: '#E8EDF5',
    muted: '#94A3B8',
  },
}

export function RemotionRoot() {
  return (
    <Composition
      id="BrandReel"
      component={BrandReel}
      durationInFrames={REEL_DURATION_IN_FRAMES}
      fps={REEL_FPS}
      width={REEL_WIDTH}
      height={REEL_HEIGHT}
      defaultProps={defaultProps}
    />
  )
}
