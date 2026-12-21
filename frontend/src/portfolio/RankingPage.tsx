import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../lib/api/portfolio'
import { getRanking, type Ranking } from '../lib/api/portfolioLab'
import { fdate, money, num, pct, tone } from './format'
import { Card, ErrorBox, Loading, MockTag } from './ui'

const SORTS: { key: string; label: string }[] = [
  { key: 'since_creation', label: 'Return since creation' }, { key: 'daily', label: 'Today' }, { key: 'annualized', label: 'Annualized' },
  { key: 'volatility', label: 'Volatility (lowest first)' }, { key: 'sharpe', label: 'Sharpe' }, { key: 'max_drawdown', label: 'Max drawdown (shallowest first)' },
]

export function RankingPage() {
  const [sort, setSort] = useState('since_creation')
  const [data, setData] = useState<Ranking | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [updated, setUpdated] = useState<Date | null>(null)

  const load = useCallback(async (refresh: boolean) => {
    try { setData(await getRanking(sort, refresh)); setError(null); setUpdated(new Date()) } catch (e) { setError(errorMessage(e)) } finally { setLoading(false) }
  }, [sort])
  useEffect(() => {
    setLoading(true)
    void load(true)
    const t = window.setInterval(() => void load(true), 60000)  // follows the market: prices older than 15 minutes are re-pulled server-side
    return () => window.clearInterval(t)
  }, [load])

  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <div><h1 className="pf-h1">My portfolio ranking</h1>
          <p className="pf-sub">Actual market performance from the day each portfolio was <b>created</b> — not from its historical simulation date. Updates automatically.</p></div>
        <div className="pf-dim" style={{ fontSize: 12 }}>{updated ? `Refreshed ${updated.toLocaleTimeString()} · data as of ${fdate(data?.as_of)}` : ''}</div>
      </div>
      <div className="pf-range">{SORTS.map((s) => <button key={s.key} className={`pf-btn sm ${sort === s.key ? 'on' : ''}`} onClick={() => setSort(s.key)}>{s.label}</button>)}</div>
      {error && <ErrorBox message={error} retry={() => load(true)} />}
      {loading && !data ? <Loading what="Ranking portfolios" /> : data && (
        <>
          {data.rows.length === 0 ? <div className="pf-empty">No portfolios yet. <Link to="/portfolio/new" style={{ color: 'var(--pf-accent)' }}>Create one</Link>.</div> : (
            <Card>
              <div className="pf-scroll"><table className="pf-table pf-rank">
                <thead><tr><th>#</th><th>Portfolio</th><th>Created</th><th className="pf-sel">Since creation</th><th>Today</th><th>Annualized</th><th>Volatility</th><th>Sharpe</th><th>Max DD</th><th className="pf-muted">Historical simulation<br /><span style={{ textTransform: 'none', letterSpacing: 0 }}>(not ranked)</span></th></tr></thead>
                <tbody>{data.rows.map((r) => {
                  const gap = (k: string) => r.gaps?.[k]
                  const cell = (v: number | null | undefined, k: string, f: (x: number) => string, signed = false) => v === null || v === undefined
                    ? <td className="pf-dim" title={gap(k) ?? ''}>—</td> : <td className={signed ? tone(v) : ''}>{f(v)}</td>
                  return (
                    <tr key={r.id}>
                      <td>{r.rank ?? '—'}</td>
                      <td><Link to={`/portfolio/${r.id}`}>{r.name}</Link> <MockTag mode={r.mode} />{r.status !== 'ok' && <div className="pf-dim" style={{ fontSize: 11, whiteSpace: 'normal' }}>{r.reason}</div>}</td>
                      <td>{fdate(r.created)}<div className="pf-dim" style={{ fontSize: 11 }}>{r.trading_days ?? 0} sessions</div></td>
                      {cell(r.since_creation, 'since_creation', (x) => pct(x, 2, true), true)}
                      {cell(r.today, 'today', (x) => pct(x, 2, true), true)}
                      {cell(r.annualized, 'annualized', (x) => pct(x, 1, true), true)}
                      {cell(r.volatility, 'volatility', (x) => pct(x, 1))}
                      {cell(r.sharpe, 'sharpe', (x) => num(x))}
                      {cell(r.max_drawdown, 'max_drawdown', (x) => pct(x, 1))}
                      <td className="pf-muted">{r.historical_simulation_return === null || r.historical_simulation_return === undefined ? '—' : pct(r.historical_simulation_return, 1, true)}<div style={{ fontSize: 11 }}>from {fdate(r.historical_start)}</div></td>
                    </tr>
                  )
                })}</tbody>
              </table></div>
              <p className="pf-note">Hover a “—” to see why a figure is unavailable (for example, annualizing needs at least 30 days; volatility and Sharpe need 30 trading days). Values: {data.rows.filter((r) => r.current_value).map((r) => `${r.name} ${money(r.current_value, r.base_currency)}`).join(' · ')}</p>
            </Card>
          )}
          {data.refresh_problems.length > 0 && <div className="pf-banner">Some prices could not be refreshed and the last cached close is used: {data.refresh_problems.join('; ')}</div>}
          <Card title="Three different numbers — never confuse them">
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              <li><b>Today</b> — {data.definitions.today}</li>
              <li><b>Since creation</b> — {data.definitions.since_creation}</li>
              <li><b>Historical simulation</b> — {data.definitions.historical_simulation_return}</li>
            </ul>
          </Card>
        </>
      )}
    </>
  )
}
