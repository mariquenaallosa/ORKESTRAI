import { Composition } from 'remotion'

import {
  AldiscoReel,
  REEL_DURATION_IN_FRAMES,
  REEL_FPS,
  REEL_HEIGHT,
  REEL_WIDTH,
  type AldiscoReelProps,
} from './compositions/AldiscoReel.tsx'

const defaultProps: AldiscoReelProps = {
  title: 'Aldisco',
  subtitle: 'Radio, streaming and vinyl culture',
}

export function RemotionRoot() {
  return (
    <Composition
      id="AldiscoReel"
      component={AldiscoReel}
      durationInFrames={REEL_DURATION_IN_FRAMES}
      fps={REEL_FPS}
      width={REEL_WIDTH}
      height={REEL_HEIGHT}
      defaultProps={defaultProps}
    />
  )
}
