import { useEffect, useState } from 'react'
import { cached } from './cache'
import { HBars, LineChart } from './charts'
import { errorMessage, type Analysis } from '../lib/api/portfolio'
import { fdate, money, PALETTE, pct, tone } from './format'
import { Card } from './ui'

interface Period { dates: string[]; values: Record<string, number[]>; start: string; end: string; invested: number; holdings: { symbol: string; initial_amount: number; return_pct: number }[] }

const short = (s: string) => s.replace(/\.(NS|BO)$/, '')

/** "What if I had split the same money differently?" using each stock's actual return over the same dates. */
export function WhatIf({ a }: { a: Analysis }) {
  const ccy = a.portfolio.base_currency
  const own = { start: String(a.execution_start).slice(0, 10), end: String(a.as_of).slice(0, 10) }
  const [from, setFrom] = useState(own.start)
  const [to, setTo] = useState(own.end)
  const [period, setPeriod] = useState<Period | null>(null)
  const [error, setError] = useState<string | null>(null)
  const changed = from !== own.start || to !== own.end
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    setError(null); setPeriod(null)
    if (!changed || !from || !to) { setLoading(false); return }
    let live = true
    setLoading(true)
    cached<Period>(`/api/v1/portfolio/portfolios/${a.portfolio.id}/period?start=${from}&end=${to}`)
      .then((r) => { if (live) setPeriod(r) })
      .catch((e) => { if (live) setError(errorMessage(e)) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [from, to])
  const invested = period?.invested ?? a.summary.invested
  const rows = (period?.holdings ?? a.holdings).filter((h) => h.return_pct !== null && h.return_pct !== undefined)
  const total = rows.reduce((t, h) => t + h.initial_amount, 0)
  const mine = rows.map((h) => (h.initial_amount / total) * 100)
  const [custom, setCustom] = useState<string[]>(() => mine.map((w) => String(Math.round(w))))
  if (rows.length < 2) return null

  const result = (weights: number[]) => weights.reduce((t, w, i) => t + (w / 100) * (rows[i].return_pct as number), 0)
  const base = result(mine)
  // Put 10 more points into one stock and take them from the others in proportion to their size.
  const tilt = (k: number) => {
    const add = Math.min(10, 100 - mine[k])
    return mine.map((w, i) => (i === k ? w + add : w - (add * w) / (100 - mine[k])))
  }
  const scenarios = [
    { name: 'Your mix', weights: mine },
    { name: 'Equal split', weights: rows.map(() => 100 / rows.length) },
    ...rows.map((h, k) => ({ name: `More ${short(h.symbol)} (+10)`, weights: tilt(k) })).filter((_, k) => mine[k] < 99.5),
  ]
  const typed = custom.map((x) => Number(x) || 0)
  const sum = typed.reduce((t, w) => t + w, 0)
  const valid = Math.abs(sum - 100) < 0.5 && typed.every((w) => w >= 0)

  // Value over time of the same money under a split: each stock's growth since it was bought, weighted.
  const dates = period?.dates ?? a.series?.dates ?? []
  const values = period?.values ?? a.series?.holdings ?? {}
  const path = (weights: number[]) => dates.map((_, t) => invested * weights.reduce((sum, w, i) => {
    const v = values[rows[i].symbol]?.[t]
    return sum + (w / 100) * (v && v > 0 ? v / rows[i].initial_amount : 1) // cash until that stock was bought
  }, 0))
  const lines = [
    { name: 'Your mix', values: path(mine), color: PALETTE[0] },
    { name: 'Equal split', values: path(mine.map(() => 100 / mine.length)), color: PALETTE[1] },
    ...(valid && typed.some((w, i) => Math.abs(w - mine[i]) >= 1) ? [{ name: 'Your own', values: path(typed), color: PALETTE[4] }] : []),
  ]

  const cells = (weights: number[]) => {
    const r = result(weights)
    const diff = (r - base) * invested
    return (
      <>
        <td className={tone(r)}><b>{pct(r, 1, true)}</b></td>
        <td>{money(invested * (1 + r), ccy)}</td>
        <td className={Math.abs(diff) < 1 ? 'pf-dim' : tone(diff)}>{Math.abs(diff) < 1 ? '—' : `${diff > 0 ? '+' : ''}${money(diff, ccy)}`}</td>
      </>
    )
  }

  return (
    <Card title="What if you had split the money differently?">
      <div className="pf-row" style={{ marginBottom: 10 }}>
        <label>Buy on <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Value on <input type="date" value={to} min={from} max={own.end} onChange={(e) => setTo(e.target.value)} /></label>
        {changed && <button type="button" className="pf-btn sm" onClick={() => { setFrom(own.start); setTo(own.end) }}>Back to my dates</button>}
      </div>
      {loading && <p className="pf-dim">Working it out…</p>}
      {error && <p className="pf-neg">{error}</p>}
      {period && <p className="pf-note">Showing {fdate(period.start)} → {fdate(period.end)} (nearest trading days).</p>}
      {(!changed || period) && <div className="pf-scroll">
        <table className="pf-table">
          <thead>
            <tr><th>Scenario</th>{rows.map((h) => <th key={h.symbol}>{short(h.symbol)} %</th>)}<th>Return</th><th>Value on end date</th><th>vs your mix</th></tr>
          </thead>
          <tbody>
            {scenarios.map((s) => (
              <tr key={s.name}><td>{s.name}</td>{s.weights.map((w, i) => <td key={i}>{Math.round(w)}</td>)}{cells(s.weights)}</tr>
            ))}
            <tr>
              <td><b>Try your own</b></td>
              {rows.map((h, i) => (
                <td key={h.symbol}>
                  <input type="number" min={0} max={100} style={{ width: 70 }} aria-label={`${short(h.symbol)} percent`} value={custom[i] ?? ''}
                    onChange={(e) => setCustom((old) => old.map((x, j) => (j === i ? e.target.value : x)))} />
                </td>
              ))}
              {valid ? cells(typed) : <td colSpan={3} className="pf-dim">Make the total 100 (now {Math.round(sum)})</td>}
            </tr>
          </tbody>
        </table>
      </div>}
      {(!changed || period) && (
        <>
          <p><b>Return of each scenario</b></p>
          <HBars rows={[...scenarios, ...(valid ? [{ name: 'Your own', weights: typed }] : [])].map((s) => ({ name: s.name, value: result(s.weights) }))} format={(v) => pct(v, 1, true)} />
          {dates.length > 1 && (
            <>
              <p><b>Value over time</b> <span className="pf-dim">(dashed line = money put in; type your own split above to add a line)</span></p>
              <LineChart dates={dates} series={lines} format={(v) => money(v, ccy)} baseline={invested} height={260} />
            </>
          )}
        </>
      )}
      <p className="pf-note">Same {money(invested, ccy)}, same buy dates, using what each stock actually returned over these dates (dividends included). This looks back; it does not predict.</p>
    </Card>
  )
}
