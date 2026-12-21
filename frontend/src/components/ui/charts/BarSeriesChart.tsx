import { formatCurrencyCompact } from '../../../lib/financialFormat'
import './charts.css'

export interface BarGroup {
  label: string
  /** One or more named series per group (e.g. gross vs. after-tax synergy for one year). */
  bars: { name: string; value: number; className?: string }[]
}

/** A plain SVG grouped bar chart - used for per-year synergy breakdowns,
 * target-vs-peer comparisons, etc. Never fabricates a bar for missing data;
 * callers filter those out before passing `groups` in. */
export function BarSeriesChart({ groups, height = 160 }: { groups: BarGroup[]; height?: number }) {
  if (groups.length === 0) return <p className="chart-unavailable">No data to chart.</p>

  const width = Math.max(280, groups.length * 90)
  const padding = 32
  const allValues = groups.flatMap((g) => g.bars.map((b) => b.value))
  const max = Math.max(...allValues, 0)
  const groupWidth = (width - padding * 2) / groups.length

  return (
    <svg className="chart-bar-series" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Bar chart">
      <line x1={padding} y1={height - padding} x2={width - padding} y2={height - padding} className="chart-axis" />
      {groups.map((group, gi) => {
        const barWidth = (groupWidth - 12) / Math.max(group.bars.length, 1)
        return (
          <g key={group.label}>
            {group.bars.map((bar, bi) => {
              const barHeight = max > 0 ? (bar.value / max) * (height - padding * 2) : 0
              const x = padding + gi * groupWidth + bi * barWidth + 6
              return (
                <rect
                  key={bar.name}
                  x={x}
                  y={height - padding - barHeight}
                  width={Math.max(barWidth - 4, 2)}
                  height={barHeight}
                  className={bar.className ?? 'chart-bar'}
                >
                  <title>{`${group.label} · ${bar.name}: ${formatCurrencyCompact(bar.value)}`}</title>
                </rect>
              )
            })}
            <text x={padding + gi * groupWidth + groupWidth / 2 - 6} y={height - padding + 14} className="chart-tick-label" textAnchor="middle">
              {group.label}
            </text>
          </g>
        )
      })}
      <text x={padding} y={12} className="chart-tick-label">{formatCurrencyCompact(max)}</text>
    </svg>
  )
}
