import { useState } from 'react'
import { pct, tone } from './format'

interface Point { date: string; stock: number; industry: number }

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** One month at a time: every date is a square showing the stock, the industry and the difference. */
export function MonthCalendar({ days, name, industry, bought }: { days: Point[]; name: string; industry: string; bought: string }) {
  const months = [...new Set(days.map((d) => d.date.slice(0, 7)))]
  const [at, setAt] = useState(months.length - 1)
  const month = months[Math.min(at, months.length - 1)]
  const [year, mon] = month.split('-').map(Number)
  const length = new Date(Date.UTC(year, mon, 0)).getUTCDate()
  const lead = (new Date(Date.UTC(year, mon - 1, 1)).getUTCDay() + 6) % 7
  const byDate = new Map(days.map((d) => [d.date, d]))
  const last = days[days.length - 1].date
  const title = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
  const inMonth = days.filter((d) => d.date.startsWith(month))
  const count = (test: (d: Point) => boolean) => inMonth.filter(test).length

  return (
    <>
      <div className="pf-cal-head">
        <button type="button" className="pf-btn sm" disabled={at <= 0} onClick={() => setAt(at - 1)} aria-label="Previous month">‹</button>
        <select value={at} onChange={(e) => setAt(Number(e.target.value))} aria-label="Month">
          {months.map((m, i) => <option key={m} value={i}>{title(m)}</option>)}
        </select>
        <button type="button" className="pf-btn sm" disabled={at >= months.length - 1} onClick={() => setAt(at + 1)} aria-label="Next month">›</button>
        <span className="pf-dim">
          <b className="pf-pos">{count((d) => d.stock > 0)} up</b> · <b className="pf-neg">{count((d) => d.stock < 0)} down</b> · beat industry {count((d) => d.stock > d.industry)} of {inMonth.length} days
        </span>
      </div>
      <div className="pf-cal">
        {WEEKDAYS.map((w) => <div key={w} className="pf-cal-day">{w}</div>)}
        {Array.from({ length: lead }, (_, i) => <div key={`x${i}`} />)}
        {Array.from({ length }, (_, i) => {
          const date = `${month}-${String(i + 1).padStart(2, '0')}`
          const d = byDate.get(date)
          const weekend = (lead + i) % 7 > 4
          if (!d) {
            return <div key={date} className="pf-cal-cell off"><b>{i + 1}</b><span>{date > last || date < bought ? '' : weekend ? 'Weekend' : 'No data'}</span></div>
          }
          const diff = d.stock - d.industry
          return (
            <div key={date} className={`pf-cal-cell ${d.stock > 0 ? 'up' : d.stock < 0 ? 'down' : ''}`}>
              <b>{i + 1}</b>
              <span><i>{name}</i><em className={tone(d.stock)}>{pct(d.stock, 1, true)}</em></span>
              <span><i>{industry.replace('NIFTY ', '')}</i><em className={tone(d.industry)}>{pct(d.industry, 1, true)}</em></span>
              <span className="diff"><i>Diff</i><em className={tone(diff)}>{pct(diff, 1, true)}</em></span>
            </div>
          )
        })}
      </div>
    </>
  )
}
