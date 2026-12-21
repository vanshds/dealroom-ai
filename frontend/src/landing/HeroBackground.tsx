import { useMemo } from 'react'
import { seededSeries } from './data'

const W = 1600
const H = 900

function line(seed: number, baseY: number, amplitude: number, drift: number): string {
  const series = seededSeries(seed, 90, drift, 0.016, 100)
  const min = Math.min(...series)
  const span = Math.max(...series) - min || 1
  return series
    .map((v, i) => `${i === 0 ? 'M' : 'L'}${((i / (series.length - 1)) * W).toFixed(1)},${(baseY - ((v - min) / span) * amplitude).toFixed(1)}`)
    .join(' ')
}

function lastPoint(d: string): [number, number] {
  const parts = d.split(' ')
  const [x, y] = parts[parts.length - 1].slice(1).split(',')
  return [Number(x), Number(y)]
}

/** Backdrop: hairline grid, one large faint market chart with companion series and a volume field. Gentle looping motion (CSS only; off for reduced-motion). */
export function HeroBackground() {
  const main = useMemo(() => line(101, 640, 360, 0.0022), [])
  const companions = useMemo(() => [line(202, 700, 300, 0.0014), line(303, 560, 240, 0.0018), line(404, 760, 200, 0.001)], [])
  const volume = useMemo(() => seededSeries(505, 96, 0, 0.3, 40).map((v) => Math.max(6, Math.abs(v))), [])
  const maxVolume = Math.max(...volume)
  const gridY = [180, 330, 480, 630, 780]
  const [endX, endY] = useMemo(() => lastPoint(main), [main])

  return (
    <div className="lp-bg" aria-hidden="true">
      <div className="lp-bg-grid" />
      <svg className="lp-bg-svg" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice">
        {gridY.map((y) => (
          <g key={y}>
            <line x1="0" x2={W} y1={y} y2={y} className="lp-bg-hair" />
            <text x={W - 14} y={y - 6} className="lp-bg-axis" textAnchor="end">{(6200 - y * 1.4).toFixed(0)}</text>
          </g>
        ))}
        {volume.map((v, i) => (
          <rect key={i} className="lp-bg-vol" style={{ animationDelay: `${(i % 12) * -0.45}s` }} x={i * (W / volume.length) + 2} width={W / volume.length - 5} y={H - (v / maxVolume) * 110} height={(v / maxVolume) * 110} />
        ))}
        {companions.map((d, i) => <path key={i} d={d} className={`lp-bg-line lp-bg-line-dim lp-bg-drift-${i}`} fill="none" />)}
        <g className="lp-bg-reveal">
          <path d={`${main} L${W},${H} L0,${H} Z`} className="lp-bg-area" />
          <path d={main} className="lp-bg-line lp-bg-line-main" fill="none" />
        </g>
        <circle cx={endX} cy={endY} r="4" className="lp-bg-dot" />
        <circle cx={endX} cy={endY} r="4" className="lp-bg-ping" />
      </svg>
      <div className="lp-bg-scan" />
      <div className="lp-bg-vignette" />
    </div>
  )
}
