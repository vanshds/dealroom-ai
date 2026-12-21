import { motion } from 'framer-motion'
import { pct } from './format'

/** Vertical bar chart of monthly returns: gains rise above the zero line, losses hang below it. */
export function MonthBars({ rows }: { rows: { month: string; return: number }[] }) {
  if (!rows.length) return <div className="pf-dim">No full month yet.</div>
  const up = Math.max(0, ...rows.map((r) => r.return))
  const down = Math.max(0, ...rows.map((r) => -r.return))
  const span = up + down || 1
  const W = 480, H = 240, top = 18, bottom = 34
  const scale = (H - top - bottom - 14) / span
  const zero = top + up * scale
  const step = W / rows.length
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }} role="img" aria-label="Monthly returns bar chart">
      <line x1="0" x2={W} y1={zero} y2={zero} stroke="#c3c8da" />
      {rows.map((r, i) => {
        const gain = r.return >= 0
        const h = Math.max(Math.abs(r.return) * scale, 1)
        const x = i * step + step / 2
        const [y, m] = r.month.split('-')
        return (
          <g key={r.month}>
            <title>{`${r.month}: ${pct(r.return, 1, true)}`}</title>
            <motion.rect x={x - step * 0.3} width={step * 0.6} rx="3" fill={gain ? '#059669' : '#d13b5a'}
              initial={{ height: 0, y: zero }} animate={{ height: h, y: gain ? zero - h : zero }} transition={{ delay: i * 0.04, duration: 0.45 }} />
            <text x={x} y={gain ? zero - h - 5 : zero + h + 12} textAnchor="middle" fontSize="10" fontWeight="600" fill={gain ? '#047857' : '#b3203f'}>{pct(r.return, 1, true)}</text>
            <text x={x} y={H - 14} textAnchor="middle" fontSize="11" fill="#646b87">{new Date(Number(y), Number(m) - 1).toLocaleString('en', { month: 'short' })}</text>
            {(i === 0 || m === '01') && <text x={x} y={H - 2} textAnchor="middle" fontSize="10" fill="#646b87">{y}</text>}
          </g>
        )
      })}
    </svg>
  )
}
