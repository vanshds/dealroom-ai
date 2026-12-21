import { useMemo, useRef, useState } from 'react'
import { fdate, PALETTE } from './format'

export interface LineSeries { name: string; values: (number | null)[]; color?: string; dashed?: boolean }

interface LineProps {
  dates: string[]; series: LineSeries[]; height?: number; format?: (v: number) => string; baseline?: number | null; area?: boolean
  /** Log scale: for a stock that grew many times over, so the early years and the second line stay visible. */
  log?: boolean
}

/** Interactive multi-line SVG chart with a hover crosshair. Pure SVG, no dependencies. */
export function LineChart({ dates, series, height = 300, format = (v) => v.toFixed(1), baseline = null, area = false, log = false }: LineProps) {
  const ref = useRef<SVGSVGElement>(null)
  const [hover, setHover] = useState<number | null>(null)
  const W = 900
  const H = height
  const pad = { l: 58, r: 14, t: 12, b: 24 }

  const { min, max } = useMemo(() => {
    let lo = Infinity
    let hi = -Infinity
    for (const s of series) for (const v of s.values) if (v !== null && Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v) }
    if (baseline !== null) { lo = Math.min(lo, baseline); hi = Math.max(hi, baseline) }
    if (!Number.isFinite(lo)) { lo = 0; hi = 1 }
    if (log && lo > 0) return { min: Math.log(lo) - 0.05, max: Math.log(hi) + 0.05 }
    const span = hi - lo || 1
    const floor = lo >= 0 ? Math.max(0, lo - span * 0.05) : lo - span * 0.05  // never draw an axis below zero for a line that never goes below zero
    return { min: floor, max: hi + span * 0.05 }
  }, [series, baseline, log])
  const t = (v: number) => (log ? Math.log(v) : v)

  const n = dates.length
  const x = (i: number) => pad.l + (n <= 1 ? 0 : (i / (n - 1)) * (W - pad.l - pad.r))
  const y = (v: number) => pad.t + (1 - (t(v) - min) / (max - min)) * (H - pad.t - pad.b)
  const path = (values: (number | null)[]) => {
    let d = ''
    let pen = false
    values.forEach((v, i) => {
      if (v === null || !Number.isFinite(v)) { pen = false; return }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
      pen = true
    })
    return d
  }
  const ticks = Array.from({ length: 5 }, (_, i) => { const v = min + ((max - min) * i) / 4; return log ? Math.exp(v) : v })
  const xTicks = n ? [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(f * (n - 1))))] : []

  const onMove = (e: React.MouseEvent) => {
    const box = ref.current?.getBoundingClientRect()
    if (!box || !n) return
    const px = ((e.clientX - box.left) / box.width) * W
    setHover(Math.max(0, Math.min(n - 1, Math.round(((px - pad.l) / (W - pad.l - pad.r)) * (n - 1)))))
  }

  if (!n) return <div className="pf-empty">No data to chart.</div>
  return (
    <div className="pf-chart">
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} className="pf-grid" />
            <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" className="pf-axis">{format(t)}</text>
          </g>
        ))}
        {xTicks.map((i) => <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'} className="pf-axis">{fdate(dates[i])}</text>)}
        {baseline !== null && <line x1={pad.l} x2={W - pad.r} y1={y(baseline)} y2={y(baseline)} className="pf-baseline" />}
        {area && series[0] && <path d={`${path(series[0].values)}L${x(n - 1)},${H - pad.b}L${x(0)},${H - pad.b}Z`} fill={series[0].color ?? PALETTE[0]} opacity={0.12} />}
        {series.map((s, i) => <path key={s.name} d={path(s.values)} fill="none" stroke={s.color ?? PALETTE[i % PALETTE.length]} strokeWidth={1.7} strokeDasharray={s.dashed ? '5 4' : undefined} />)}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={H - pad.b} className="pf-cross" />}
      </svg>
      {hover !== null && (
        <div className="pf-tip" style={{ left: `${Math.min(75, (x(hover) / W) * 100)}%` }}>
          <b>{fdate(dates[hover])}</b>
          {series.map((s, i) => (
            <div key={s.name}><span style={{ background: s.color ?? PALETTE[i % PALETTE.length] }} />{s.name}: {s.values[hover] === null || s.values[hover] === undefined ? '—' : format(s.values[hover] as number)}</div>
          ))}
        </div>
      )}
      {series.length > 1 && (
        <div className="pf-legend">{series.map((s, i) => <span key={s.name}><i style={{ background: s.color ?? PALETTE[i % PALETTE.length] }} />{s.name}</span>)}</div>
      )}
    </div>
  )
}

export function HBars({ rows, format }: { rows: { name: string; value: number; color?: string }[]; format: (v: number) => string }) {
  const max = Math.max(...rows.map((r) => Math.abs(r.value)), 1e-9)
  return (
    <div className="pf-bars">
      {rows.map((r, i) => (
        <div key={r.name} className="pf-bar-row">
          <span className="pf-bar-name" title={r.name}>{r.name}</span>
          <span className="pf-bar-track">
            <span className="pf-bar-fill" style={{ width: `${(Math.abs(r.value) / max) * 100}%`, background: r.color ?? (r.value < 0 ? 'var(--pf-neg)' : PALETTE[i % PALETTE.length]) }} />
          </span>
          <span className="pf-bar-val">{format(r.value)}</span>
        </div>
      ))}
    </div>
  )
}

export function Heatmap({ names, matrix }: { names: string[]; matrix: (number | null)[][] }) {
  const color = (v: number | null) => (v === null ? 'transparent' : v >= 0 ? `rgba(255,122,144,${Math.min(1, Math.abs(v)) * 0.75})` : `rgba(76,194,255,${Math.min(1, Math.abs(v)) * 0.75})`)
  return (
    <div className="pf-heat" style={{ gridTemplateColumns: `90px repeat(${names.length}, minmax(44px, 1fr))` }}>
      <span />
      {names.map((n) => <span key={n} className="pf-heat-h" title={n}>{n}</span>)}
      {matrix.map((row, i) => (
        <div key={names[i]} style={{ display: 'contents' }}>
          <span className="pf-heat-h pf-heat-row" title={names[i]}>{names[i]}</span>
          {row.map((v, j) => <span key={j} className="pf-heat-c" style={{ background: color(v) }}>{v === null ? '—' : v.toFixed(2)}</span>)}
        </div>
      ))}
    </div>
  )
}

export function Scatter({ points, xLabel, yLabel }: { points: { name: string; x: number; y: number }[]; xLabel: string; yLabel: string }) {
  const W = 520
  const H = 300
  const pad = 46
  const xs = points.map((p) => p.x)
  const ys = points.map((p) => p.y)
  const xmin = Math.min(0, ...xs)
  const xmax = Math.max(...xs, 0.01) * 1.15
  const ymin = Math.min(0, ...ys) * 1.15
  const ymax = Math.max(...ys, 0.01) * 1.15
  const sx = (v: number) => pad + ((v - xmin) / (xmax - xmin || 1)) * (W - pad - 14)
  const sy = (v: number) => H - pad - ((v - ymin) / (ymax - ymin || 1)) * (H - pad - 14)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="pf-scatter" role="img">
      <line x1={pad} x2={W - 8} y1={sy(0)} y2={sy(0)} className="pf-baseline" />
      <line x1={pad} x2={pad} y1={8} y2={H - pad} className="pf-grid" />
      <text x={W / 2} y={H - 8} textAnchor="middle" className="pf-axis">{xLabel}</text>
      <text x={12} y={H / 2} className="pf-axis" transform={`rotate(-90 12 ${H / 2})`} textAnchor="middle">{yLabel}</text>
      {points.map((p, i) => (
        <g key={p.name}>
          <circle cx={sx(p.x)} cy={sy(p.y)} r={7} fill={PALETTE[i % PALETTE.length]} opacity={0.9} />
          <text x={sx(p.x) + 11} y={sy(p.y) + 4} className="pf-axis" fill="currentColor">{p.name}</text>
        </g>
      ))}
    </svg>
  )
}

export interface ColumnSeries { name: string; values: (number | null)[]; color?: string }

/** Grouped column chart. Periods with no data for a series are drawn as gaps, never as zero bars. */
export function ColumnChart({ labels, series, format, height = 200, width = 900 }: { labels: string[]; series: ColumnSeries[]; format: (v: number) => string; height?: number; width?: number }) {
  const W = width
  const pad = { l: width < 900 ? 78 : 64, r: 12, t: 14, b: 26 }
  const all = series.flatMap((s) => s.values).filter((v): v is number => v !== null && Number.isFinite(v))
  if (!all.length) return <div className="pf-empty">No data to chart.</div>
  const lo = Math.min(0, ...all)
  const hi = Math.max(0, ...all)
  const span = hi - lo || 1
  const y = (v: number) => pad.t + (1 - (v - lo) / span) * (height - pad.t - pad.b)
  const group = (W - pad.l - pad.r) / labels.length
  const bar = Math.min(34, (group * 0.78) / series.length)
  const ticks = Array.from({ length: 5 }, (_, i) => lo + (span * i) / 4)
  return (
    <div className="pf-chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img">
        {ticks.map((t) => <g key={t}><line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} className="pf-grid" /><text x={pad.l - 8} y={y(t) + 4} textAnchor="end" className="pf-axis">{format(t)}</text></g>)}
        <line x1={pad.l} x2={W - pad.r} y1={y(0)} y2={y(0)} className="pf-baseline" />
        {labels.map((l, i) => (
          <g key={l}>
            <text x={pad.l + group * i + group / 2} y={height - 8} textAnchor="middle" className="pf-axis">{l}</text>
            {series.map((s, k) => {
              const v = s.values[i]
              if (v === null || v === undefined) return null
              const x0 = pad.l + group * i + (group - bar * series.length) / 2 + bar * k
              return <rect key={k} x={x0} y={Math.min(y(v), y(0))} width={bar - 2} height={Math.abs(y(v) - y(0))} fill={s.color ?? PALETTE[k % PALETTE.length]}><title>{`${s.name} ${l}: ${format(v)}`}</title></rect>
            })}
          </g>
        ))}
      </svg>
      {series.length > 1 && <div className="pf-legend">{series.map((s, i) => <span key={s.name}><i style={{ background: s.color ?? PALETTE[i % PALETTE.length] }} />{s.name}</span>)}</div>}
    </div>
  )
}

/** Parameter-sensitivity heatmap: colour by value, outline = stable region, marker = best cell, ring = recommended cell. */
export function HeatGrid({ xs, ys, grid, stable, best, recommended, format, xLabel, yLabel }: {
  xs: number[]; ys: number[]; grid: (number | null)[][]; stable?: boolean[][]; best?: { x: number; y: number | null }; recommended?: { x: number; y: number | null }
  format: (v: number) => string; xLabel: string; yLabel?: string
}) {
  const rows = ys.length ? ys : [0]
  const vals = grid.flat().filter((v): v is number => v !== null)
  const lo = Math.min(...vals)
  const hi = Math.max(...vals)
  const shade = (v: number | null) => (v === null ? 'transparent' : v >= 0 ? `rgba(111,207,138,${0.12 + 0.6 * (hi > 0 ? v / hi : 0)})` : `rgba(232,120,140,${0.12 + 0.6 * (lo < 0 ? v / lo : 0)})`)
  return (
    <div className="pf-heat-wrap">
      <div className="pf-dim" style={{ fontSize: 11 }}>{yLabel ? `${yLabel} ↓` : ''} · {xLabel} →</div>
      <div className="pf-heat" style={{ gridTemplateColumns: `70px repeat(${xs.length}, minmax(60px, 1fr))` }}>
        <span />{xs.map((x) => <span key={x} className="pf-heat-h">{x}</span>)}
        {rows.map((y, yi) => (
          <div key={yi} style={{ display: 'contents' }}>
            <span className="pf-heat-h pf-heat-row">{ys.length ? y : ''}</span>
            {xs.map((x, xi) => {
              const isBest = best && best.x === x && (best.y ?? 0) === (ys.length ? y : 0)
              const isRec = recommended && recommended.x === x && (recommended.y ?? 0) === (ys.length ? y : 0)
              return <span key={xi} className="pf-heat-c" style={{ background: shade(grid[yi][xi]), outline: stable?.[yi]?.[xi] ? '1px solid var(--pf-pos)' : undefined, boxShadow: isRec ? 'inset 0 0 0 2px var(--pf-accent)' : undefined }}
                title={isBest ? 'highest result (not necessarily robust)' : isRec ? 'recommended: centre of the most stable region' : ''}>{grid[yi][xi] === null ? '—' : format(grid[yi][xi] as number)}{isBest ? ' ▲' : ''}</span>
            })}
          </div>
        ))}
      </div>
    </div>
  )
}
