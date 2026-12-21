import { useState } from 'react'
import { cached } from './cache'
import { fdate, pct, tone } from './format'
import { MonthCalendar } from './MonthCalendar'
import { Card, ErrorBox, Kpi, Loading, useAsync } from './ui'

interface Point { date: string; stock: number; industry: number }
interface Data { industry: string; bought: string; days: Point[] }
type Size = 'Daily' | 'Weekly' | 'Monthly'

const UNIT: Record<Size, string> = { Daily: 'days', Weekly: 'weeks', Monthly: 'months' }
const PAGE = 10

/** The Monday of a date's week, or its month, used to group daily returns. */
function bucket(date: string, size: Size): string {
  if (size === 'Daily') return date
  if (size === 'Monthly') return date.slice(0, 7)
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
  return d.toISOString().slice(0, 10)
}

/** Compound daily returns into one return per period. */
function group(days: Point[], size: Size): Point[] {
  const out = new Map<string, Point>()
  for (const d of days) {
    const key = bucket(d.date, size)
    const p = out.get(key)
    out.set(key, p ? { date: d.date, stock: (1 + p.stock) * (1 + d.stock) - 1, industry: (1 + p.industry) * (1 + d.industry) - 1 } : { ...d })
  }
  return [...out.values()]
}

export function IndustryCompare({ base, symbol, name }: { base: string; symbol: string; name: string }) {
  const data = useAsync(() => cached<Data>(`${base}/compare?symbol=${encodeURIComponent(symbol)}`), [base, symbol])
  const [size, setSize] = useState<Size>('Daily')
  const [count, setCount] = useState(PAGE)

  if (data.loading) return <Loading what="Comparing with the industry" />
  if (data.error || !data.data) return <ErrorBox message={data.error ?? 'Unavailable'} retry={data.reload} />
  const { industry, bought, days } = data.data
  if (!days.length) return <p>No trading days yet since you bought it.</p>

  const rows = group(days, size)
  const n = rows.length
  const unit = UNIT[size]
  const count_of = (test: (p: Point) => boolean) => rows.filter(test).length
  const upStock = count_of((p) => p.stock > 0)
  const upIndustry = count_of((p) => p.industry > 0)
  const beat = count_of((p) => p.stock > p.industry)
  const total = (k: 'stock' | 'industry') => days.reduce((t, d) => t * (1 + d[k]), 1) - 1
  const average = (k: 'stock' | 'industry') => rows.reduce((t, p) => t + p[k], 0) / n
  const best = Math.max(...rows.map((p) => p.stock))
  const worst = Math.min(...rows.map((p) => p.stock))
  const shown = [...rows].reverse().slice(0, count)
  const label = (d: string) => (size === 'Monthly' ? new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' }) : size === 'Weekly' ? `Week to ${fdate(d)}` : fdate(d))

  return (
    <Card title={`${name} vs ${industry} since ${fdate(bought)}`}>
      <div className="pf-range" role="group" aria-label="Period">
        {(Object.keys(UNIT) as Size[]).map((s) => <button key={s} className={`pf-btn sm ${s === size ? 'on' : ''}`} onClick={() => { setSize(s); setCount(PAGE) }}>{s}</button>)}
      </div>
      <div className="pf-kpis">
        <Kpi label={`Positive ${unit}`} value={`${upStock} of ${n}`} sub={`${pct(upStock / n, 0)} · industry ${pct(upIndustry / n, 0)}`} />
        <Kpi label={`Negative ${unit}`} value={`${count_of((p) => p.stock < 0)} of ${n}`} sub={`industry ${count_of((p) => p.industry < 0)}`} />
        <Kpi label={`Beat industry`} value={`${beat} of ${n}`} sub={`${unit} (${pct(beat / n, 0)})`} />
        <Kpi label="Total return" value={pct(total('stock'), 1, true)} tone={tone(total('stock'))} sub={`industry ${pct(total('industry'), 1, true)}`} />
        <Kpi label={`Average per ${unit.slice(0, -1)}`} value={pct(average('stock'), 2, true)} tone={tone(average('stock'))} sub={`industry ${pct(average('industry'), 2, true)}`} />
        <Kpi label="Best / worst" value={`${pct(best, 1, true)} / ${pct(worst, 1, true)}`} sub={`single ${unit.slice(0, -1)}`} />
      </div>
      {size === 'Daily' ? <div className="pf-scroll"><MonthCalendar days={days} name={name} industry={industry} bought={bought} /></div> : <>
      <div className="pf-scroll"><table className="pf-table">
        <thead><tr><th>Period</th><th>{name}</th><th>{industry}</th><th>Difference</th></tr></thead>
        <tbody>{shown.map((p) => (
          <tr key={p.date}><td>{label(p.date)}</td>
            <td className={tone(p.stock)}>{pct(p.stock, 1, true)}</td>
            <td className={tone(p.industry)}>{pct(p.industry, 1, true)}</td>
            <td className={tone(p.stock - p.industry)}><b>{pct(p.stock - p.industry, 1, true)}</b></td></tr>
        ))}</tbody>
      </table></div>
      {n > count && <button className="pf-btn sm" onClick={() => setCount(count + PAGE)}>Show older {unit} ({n - count} left)</button>}
      </>}
      <p className="pf-note">Difference is the stock minus the industry, in percentage points. Stock returns include dividends; Indian industry indexes do not. The first and current week or month may be partial.</p>
    </Card>
  )
}
