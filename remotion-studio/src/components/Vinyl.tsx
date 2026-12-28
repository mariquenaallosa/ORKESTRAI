import type { BrandColors } from '../../render/protocol.ts'

type VinylProps = { size: number; rotation: number; colors: BrandColors }

/** A record drawn with SVG, so no image asset or logo is needed. */
export function Vinyl({ size, rotation, colors }: VinylProps) {
  const grooves = [0.92, 0.82, 0.72, 0.62, 0.52]
  return (
    <svg
      width={size}
      height={size}
      viewBox="-100 -100 200 200"
      style={{ transform: `rotate(${rotation}deg)` }}
    >
      <circle r={100} fill="#0B0E14" />
      {grooves.map((scale) => (
        <circle
          key={scale}
          r={100 * scale}
          fill="none"
          stroke="#1F2736"
          strokeWidth={1.2}
        />
      ))}
      <path d="M -70 -70 A 99 99 0 0 1 70 -70" stroke={`${colors.accent}33`} strokeWidth={3} fill="none" />
      <circle r={34} fill={colors.primary} />
      <circle r={30} fill="none" stroke={colors.background} strokeWidth={1.5} />
      <circle r={4} fill={colors.background} />
    </svg>
  )
}
