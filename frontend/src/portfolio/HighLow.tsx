import { fdate, money, pct, tone } from './format'
import { Card, Kpi } from './ui'

interface Stats { high: number; highOn: string; low: number; lowOn: string; now: number; fall: number; fallFrom: string; fallTo: string; best: number; bestOn: string; worst: number; worstOn: string }

/** Highest, lowest, biggest fall from a peak and biggest single moves of one value line. */
function stats(dates: string[], values: number[]): Stats | null {
  const points = values.map((v, i) => ({ v, d: dates[i] })).filter((p) => p.v > 0)
  if (points.length < 2) return null
  const s: Stats = { high: points[0].v, highOn: points[0].d, low: points[0].v, lowOn: points[0].d, now: points[points.length - 1].v, fall: 0, fallFrom: points[0].d, fallTo: points[0].d, best: 0, bestOn: points[0].d, worst: 0, worstOn: points[0].d }
  let peak = points[0]
  points.forEach((p, i) => {
    if (p.v > s.high) { s.high = p.v; s.highOn = p.d }
    if (p.v < s.low) { s.low = p.v; s.lowOn = p.d }
    if (p.v > peak.v) peak = p
    if (p.v / peak.v - 1 < s.fall) { s.fall = p.v / peak.v - 1; s.fallFrom = peak.d; s.fallTo = p.d }
    if (i) {
      const move = p.v / points[i - 1].v - 1
      if (move > s.best) { s.best = move; s.bestOn = p.d }
      if (move < s.worst) { s.worst = move; s.worstOn = p.d }
    }
  })
  return s
}

export function HighLow({ dates, total, basis, holdings, ccy, range, daily }: { dates: string[]; total: number[]; basis: 'total' | 'price'; holdings: Record<string, number[]>; ccy: string; range: string; daily: boolean }) {
  const all = stats(dates, total)
  if (!all) return null
  const step = daily ? 'day' : 'step'
  return (
    <Card title={`Highest and lowest — ${range}`}>
      <div className="pf-kpis pf-onerow">
        <Kpi label="Highest value" value={money(all.high, ccy)} sub={`on ${fdate(all.highOn)}`} />
        <Kpi label="Lowest value" value={money(all.low, ccy)} sub={`on ${fdate(all.lowOn)}`} />
        <Kpi label="Now vs highest" value={pct(all.now / all.high - 1, 1, true)} tone={tone(all.now / all.high - 1)} sub={money(all.now - all.high, ccy)} />
        <Kpi label={`Biggest fall (${basis === 'total' ? 'with' : 'without'} dividends)`} value={pct(all.fall, 1, true)} tone={tone(all.fall)} sub={`${fdate(all.fallFrom)} → ${fdate(all.fallTo)}`} />
        <Kpi label={`Best ${step}`} value={pct(all.best, 1, true)} tone={tone(all.best)} sub={fdate(all.bestOn)} />
        <Kpi label={`Worst ${step}`} value={pct(all.worst, 1, true)} tone={tone(all.worst)} sub={fdate(all.worstOn)} />
      </div>
      <div className="pf-scroll"><table className="pf-table">
        <thead><tr><th>Stock</th><th>Highest value</th><th>Lowest value</th><th>Now vs highest</th><th>Biggest fall</th><th>Best {step}</th><th>Worst {step}</th></tr></thead>
        <tbody>{Object.entries(holdings).map(([symbol, values]) => {
          const s = stats(dates, values)
          if (!s) return null
          return (
            <tr key={symbol}><td><b>{symbol.replace(/\.(NS|BO)$/, '')}</b></td>
              <td>{money(s.high, ccy)}<div className="pf-dim">{fdate(s.highOn)}</div></td>
              <td>{money(s.low, ccy)}<div className="pf-dim">{fdate(s.lowOn)}</div></td>
              <td className={tone(s.now / s.high - 1)}>{pct(s.now / s.high - 1, 1, true)}</td>
              <td className={tone(s.fall)}>{pct(s.fall, 1, true)}</td>
              <td className={tone(s.best)}>{pct(s.best, 1, true)}<div className="pf-dim">{fdate(s.bestOn)}</div></td>
              <td className={tone(s.worst)}>{pct(s.worst, 1, true)}<div className="pf-dim">{fdate(s.worstOn)}</div></td></tr>
          )
        })}</tbody>
      </table></div>
      <p className="pf-note">Follows the range and the price/total return choice above. Stock rows are the value of your holding in that company, including dividends.</p>
    </Card>
  )
}
