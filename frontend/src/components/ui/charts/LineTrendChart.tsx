import { formatCurrencyCompact } from '../../../lib/financialFormat'
import './charts.css'

export interface TrendPoint {
  label: string
  value: number | null
}

/** A plain, dependency-free SVG line chart for a single financial series
 * over time (revenue, EBIT, FCF, share price, ...). Points with a null
 * value are skipped, never plotted as zero - a real data gap breaks the
 * line rather than drawing a fake dip to the axis. */
export function LineTrendChart({ points, height = 140 }: { points: TrendPoint[]; height?: number }) {
  const valid = points.filter((p): p is { label: string; value: number } => p.value !== null)
  if (valid.length < 2) {
    return <p className="chart-unavailable">Not enough data points to chart a trend.</p>
  }

  const width = 480
  const padding = 28
  const values = valid.map((p) => p.value)
  const min = Math.min(...values, 0)
  const max = Math.max(...values)
  const span = max - min || 1

  const xStep = (width - padding * 2) / (points.length - 1)
  const y = (v: number) => height - padding - ((v - min) / span) * (height - padding * 2)

  // Build the polyline only across consecutive valid points (a gap in the
  // underlying data creates a visible gap in the line, not an interpolated lie).
  const segments: string[] = []
  let current: string[] = []
  points.forEach((p, i) => {
    if (p.value === null) {
      if (current.length > 1) segments.push(current.join(' '))
      current = []
      return
    }
    current.push(`${padding + i * xStep},${y(p.value)}`)
  })
  if (current.length > 1) segments.push(current.join(' '))

  return (
    <svg className="chart-line-trend" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Trend chart">
      <line x1={padding} y1={height - padding} x2={width - padding} y2={height - padding} className="chart-axis" />
      {segments.map((seg, i) => (
        <polyline key={i} points={seg} className="chart-line" fill="none" />
      ))}
      {points.map((p, i) =>
        p.value !== null ? <circle key={i} cx={padding + i * xStep} cy={y(p.value)} r={3} className="chart-point" /> : null
      )}
      {points.map((p, i) => (
        <text key={i} x={padding + i * xStep} y={height - padding + 14} className="chart-tick-label" textAnchor="middle">
          {p.label}
        </text>
      ))}
      <text x={padding} y={12} className="chart-tick-label">{formatCurrencyCompact(max)}</text>
      <text x={padding} y={height - padding - 4} className="chart-tick-label">{formatCurrencyCompact(min)}</text>
    </svg>
  )
}
