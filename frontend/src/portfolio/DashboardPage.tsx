import { motion } from 'framer-motion'
import { Link, useNavigate } from 'react-router-dom'
import { deletePortfolio, duplicatePortfolio, getDashboard, listPortfolios, type ListRow } from '../lib/api/portfolio'
import { Candles } from './Candles'
import { HBars } from './charts'
import { fdate, label, money, pct, tone } from './format'
import { Card, ErrorBox, Loading, MockTag, useAsync } from './ui'

const STEPS = [
  ['Choose stocks', 'Add the companies and how much money goes into each.'],
  ['Choose a date', 'For example: what if you had invested on 21 Aug 2022?'],
  ['Read the results', 'Profit or loss, how risky it was, and what to look at.'],
]

export function PortfolioDashboardPage() {
  const dash = useAsync(getDashboard, [])
  if (dash.loading) return <Loading what="Loading portfolio dashboard" />
  if (dash.error || !dash.data) return <ErrorBox message={dash.error ?? 'Dashboard unavailable'} retry={dash.reload} />
  const d = dash.data
  const empty = d.portfolios.length === 0
  if (empty) {
    return (
      <>
        <div className="pf-hero">
          <Candles />
          <h1>See how your investments would have done</h1>
          <p>Pick some stocks and a start date. We show what that money would be worth, using real past prices.</p>
          <Link to="/portfolio/new" className="pf-btn">Create your first portfolio →</Link>
        </div>
        <div className="pf-steps">
          {STEPS.map(([title, text], i) => (
            <motion.div key={title} className="pf-card" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 + i * 0.1 }} whileHover={{ y: -4 }}>
              <i>{i + 1}</i><b>{title}</b><span>{text}</span>
            </motion.div>
          ))}
        </div>
        <p className="pf-note">Just curious about one company? <Link to="/portfolio/research">Research a stock</Link> instead.</p>
      </>
    )
  }
  return (
    <>
      <h1 className="pf-h1">Overview</h1>
      <p className="pf-sub">How your portfolios are doing. Click a name to see the details.</p>
      {(
        <>
          <Card title="My portfolios">
            <div className="pf-scroll">
              <table className="pf-table">
                <thead><tr><th>Name</th><th>Worth today</th><th>Profit / loss</th><th>Health (out of 100)</th><th>Style</th></tr></thead>
                <tbody>
                  {d.portfolios.map((p) => (
                    <tr key={p.id}>
                      <td><Link to={`/portfolio/${p.id}`}>{p.name}</Link> <MockTag mode={p.mode} /></td>
                      {p.status === 'ok' ? (
                        <><td>{money(p.current_value, p.base_currency, true)}</td><td className={tone(p.total_return)}>{pct(p.total_return, 1, true)}</td><td>{p.overall_score ?? '—'}</td><td>{p.profile ?? '—'}</td></>
                      ) : <td colSpan={4} className="pf-dim">Unavailable — {p.reason}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="pf-grid2" style={{ marginTop: 14 }}>
            <Card title="Where your money is">
              {Object.entries(d.market_exposure).map(([ccy, rows]) => (
                <div key={ccy} style={{ marginBottom: 10 }}><div className="pf-dim" style={{ marginBottom: 4 }}>Portfolios in {ccy}</div>
                  <HBars rows={rows.map((r) => ({ name: r.name, value: r.weight }))} format={(v) => pct(v, 0)} /></div>
              ))}
              {Object.keys(d.market_exposure).length === 0 && <div className="pf-dim">No exposure data available.</div>}
            </Card>
            <Card title="Things to watch">
              {d.top_risks.length === 0 ? <div className="pf-dim">Nothing needs attention.</div> : d.top_risks.map((r, i) => (
                <div key={i} className="pf-gap"><b>{label(r.dimension)}</b> {r.score}/100 — <Link to={`/portfolio/${r.portfolio_id}`}>{r.portfolio}</Link></div>
              ))}
            </Card>
            <Card title="Best and worst stocks">
              <HBars rows={d.top_performers.map((h) => ({ name: h.symbol, value: h.return_pct, color: 'var(--pf-pos)' }))} format={(v) => pct(v, 0, true)} />
              {d.bottom_performers.length > 0 && <><div className="pf-dim" style={{ margin: '12px 0 6px' }}>Weakest</div>
                <HBars rows={d.bottom_performers.map((h) => ({ name: h.symbol, value: h.return_pct }))} format={(v) => pct(v, 0, true)} /></>}
            </Card>
            <Card title="Summary">
              {d.insights.length === 0 ? <div className="pf-dim">Nothing notable.</div> : d.insights.map((t, i) => <div key={i} style={{ padding: '4px 0' }}>• {t}</div>)}
              <p className="pf-note">{d.insights_note} Use the AI Chat tab inside a portfolio for explanations.</p>
            </Card>
          </div>
          <Card title="Recent news" className="pf-news">
            {d.news.length === 0 ? <div className="pf-dim">No cached news yet — open a portfolio’s News tab to fetch headlines.</div> : d.news.map((n, i) => (
              <div key={i} className="pf-news-item"><span className={`pf-tag ${n.sentiment}`}>{n.sentiment}</span> <b>{n.symbol}</b> <a href={n.url} target="_blank" rel="noreferrer">{n.headline}</a>
                <div className="pf-dim">{n.source} · {fdate(n.published_at)}</div></div>
            ))}
          </Card>
          {d.portfolios.length > 1 && <p style={{ marginTop: 14 }}><Link className="pf-btn" to="/portfolio/compare">Compare portfolios →</Link></p>}
        </>
      )}
    </>
  )
}

export function PortfolioListPage() {
  const list = useAsync(listPortfolios, [])
  const navigate = useNavigate()
  if (list.loading) return <Loading what="Loading portfolios" />
  if (list.error || !list.data) return <ErrorBox message={list.error ?? 'Unavailable'} retry={list.reload} />
  const act = async (fn: () => Promise<unknown>) => { await fn(); list.reload() }
  const row = (p: ListRow) => (
    <tr key={p.id}>
      <td><Link to={`/portfolio/${p.id}`}>{p.name}</Link> <MockTag mode={p.mode} /></td>
      <td>{p.market}</td><td>{fdate(p.start_date)}</td><td>{money(p.initial_value, p.base_currency, true)}</td>
      {p.status === 'ok' ? <><td>{money(p.current_value, p.base_currency, true)}</td><td className={tone(p.total_return)}>{pct(p.total_return, 1, true)}</td></> : <td colSpan={2} className="pf-dim">{p.reason}</td>}
      <td>{p.holdings}</td>
      <td style={{ whiteSpace: 'nowrap' }}>
        <button className="pf-btn sm" onClick={() => navigate(`/portfolio/${p.id}/edit`)}>Edit</button>{' '}
        <button className="pf-btn sm" onClick={() => act(() => duplicatePortfolio(p.id))}>Duplicate</button>{' '}
        <button className="pf-btn sm danger" onClick={() => window.confirm(`Delete "${p.name}"? This cannot be undone.`) && act(() => deletePortfolio(p.id))}>Delete</button>
      </td>
    </tr>
  )
  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}><div><h1 className="pf-h1">My portfolios</h1><p className="pf-sub">Saved portfolios (real-tracking and mock).</p></div>
        <Link to="/portfolio/new" className="pf-btn primary">+ New portfolio</Link></div>
      {list.data.portfolios.length === 0 ? <div className="pf-empty">No portfolios yet.</div> : (
        <Card><div className="pf-scroll"><table className="pf-table"><thead><tr><th>Name</th><th>Market</th><th>Start</th><th>Initial</th><th>Current</th><th>Return</th><th>Holdings</th><th /></tr></thead>
          <tbody>{list.data.portfolios.map(row)}</tbody></table></div></Card>
      )}
    </>
  )
}
