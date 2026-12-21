import { useEffect, useState } from 'react'
import { cached } from './cache'
import { errorMessage } from '../lib/api/portfolio'
import { fdate, money, pct, tone } from './format'
import { Card, ErrorBox, Loading, useAsync } from './ui'
import { IndustryCompare } from './IndustryCompare'

interface Day { date: string; change: number; close: number; market: number | null }
interface Stock { symbol: string; name: string; currency: string; bought: string; days: Day[]; error: string | null }
interface Moves { threshold: number; benchmark: string; stocks: Stock[] }
interface Reason { reason: string; headline: string | null; url: string | null; source: string | null; error?: string }

const PAGE = 10
const short = (s: string) => s.replace(/\.(NS|BO)$/, '')

export function DailyTab({ id }: { id: number }) {
  const base = `/api/v1/portfolio/portfolios/${id}/big-moves`
  const data = useAsync(() => cached<Moves>(base), [id])
  const [symbol, setSymbol] = useState<string | null>(null)
  const [count, setCount] = useState(PAGE)
  const [reasons, setReasons] = useState<Record<string, Reason>>({})
  const stock = data.data?.stocks.find((s) => s.symbol === symbol) ?? data.data?.stocks[0]
  const shown = stock?.days.slice(0, count) ?? []
  // Reasons are looked up one at a time, so the AI service is not flooded.
  const next = shown.find((d) => !reasons[`${stock!.symbol}|${d.date}`])

  useEffect(() => {
    if (!stock || !next) return
    const key = `${stock.symbol}|${next.date}`
    let live = true
    cached<Reason>(`${base}/reason?symbol=${encodeURIComponent(stock.symbol)}&day=${next.date}`)
      .catch((e): Reason => ({ reason: '', headline: null, url: null, source: null, error: errorMessage(e) }))
      .then((r) => { if (live) setReasons((old) => ({ ...old, [key]: r })) })
    return () => { live = false }
  }, [base, stock?.symbol, next?.date])

  if (data.loading) return <Loading what="Finding the big days since you bought" />
  if (data.error || !data.data || !stock) return <ErrorBox message={data.error ?? 'Unavailable'} retry={data.reload} />

  const up = stock.days.filter((d) => d.change > 0).length
  return (
    <>
      <div className="pf-range" role="group" aria-label="Stock">
        {data.data.stocks.map((s) => (
          <button key={s.symbol} className={`pf-btn sm ${s.symbol === stock.symbol ? 'on' : ''}`} onClick={() => { setSymbol(s.symbol); setCount(PAGE) }}>
            {short(s.symbol)} <span className="pf-dim">({s.days.length})</span>
          </button>
        ))}
      </div>
      <IndustryCompare key={stock.symbol} base={base} symbol={stock.symbol} name={short(stock.symbol)} />
      <Card title={`${stock.name} — days with a move of 5% or more since ${fdate(stock.bought)}`}>
        {stock.error ? <ErrorBox message={stock.error} /> : stock.days.length === 0 ? <p>No day moved 5% or more since you bought it.</p> : (
          <>
            <p><b className="pf-pos">{up} up</b> · <b className="pf-neg">{stock.days.length - up} down</b></p>
            <div className="pf-scroll"><table className="pf-table">
              <thead><tr><th>Date</th><th>Move</th><th>Close</th><th>{data.data.benchmark}</th><th style={{ textAlign: 'left' }}>Why</th></tr></thead>
              <tbody>{shown.map((d) => {
                const r = reasons[`${stock.symbol}|${d.date}`]
                return (
                  <tr key={d.date}>
                    <td>{fdate(d.date)}</td>
                    <td className={tone(d.change)}><b>{d.change > 0 ? '▲' : '▼'} {pct(d.change, 1, true)}</b></td>
                    <td>{money(d.close, stock.currency)}</td>
                    <td className={tone(d.market)}>{d.market === null ? '—' : pct(d.market, 1, true)}</td>
                    <td style={{ whiteSpace: 'normal', textAlign: 'left', minWidth: 260 }}>
                      {!r ? <span className="pf-dim">Checking the news…</span>
                        : r.error ? <span className="pf-dim">{r.error}</span>
                        : r.url ? <>{r.reason} <a href={r.url} target="_blank" rel="noreferrer" title={r.headline ?? ''}>Source: {r.source}</a></>
                        : <span className="pf-dim">No clear reason found in the news.</span>}
                    </td>
                  </tr>
                )
              })}</tbody>
            </table></div>
            {stock.days.length > count && <button className="pf-btn sm" onClick={() => setCount(count + PAGE)}>Show older days ({stock.days.length - count} left)</button>}
            <p className="pf-note">Moves are from closing prices. Reasons are AI summaries of headlines from those dates; open the source to check.</p>
          </>
        )}
      </Card>
    </>
  )
}
