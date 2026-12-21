/** Static SVG sparkline. Deterministic input, no animation. */
export function Sparkline({ points, width = 120, height = 32, positive }: { points: number[]; width?: number; height?: number; positive: boolean }) {
  const min = Math.min(...points)
  const span = Math.max(...points) - min || 1
  const step = width / (points.length - 1)
  const d = points
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${(i * step).toFixed(1)},${(height - 2 - ((p - min) / span) * (height - 4)).toFixed(1)}`)
    .join(' ')
  return (
    <svg className="lp-spark" viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <path d={d} fill="none" stroke={positive ? 'var(--lp-up)' : 'var(--lp-down)'} strokeWidth="1.2" />
    </svg>
  )
}

export function Change({ value, digits = 2 }: { value: number; digits?: number }) {
  const up = value >= 0
  return <span className={up ? 'lp-up' : 'lp-down'}>{up ? '+' : '−'}{Math.abs(value).toFixed(digits)}%</span>
}

export const DemoTag = ({ children = 'DEMO DATA' }: { children?: string }) => <span className="lp-tag">{children}</span>
