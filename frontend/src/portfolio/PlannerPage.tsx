import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { createPortfolio, errorMessage } from '../lib/api/portfolio'
import { getAlternatives, getPlanner, type Alternatives, type AlertAction, type PlannerResult, type PortfolioAlert } from '../lib/api/portfolioLab'
import { fdate, label, pct } from './format'
import { Card, ErrorBox, Loading, useAsync } from './ui'

function Alternative({ portfolioId, onClose }: { portfolioId: number; onClose: () => void }) {
  const alt = useAsync<Alternatives>(() => getAlternatives(portfolioId), [portfolioId])
  const navigate = useNavigate()
  const [saving, setSaving] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (alt.loading) return <Loading what="Building alternative weightings" />
  if (alt.error || !alt.data) return <ErrorBox message={alt.error ?? 'Unavailable'} />
  const a = alt.data
  if (!a.available) return <div className="pf-gap"><b>No alternative available</b> — {a.reason} <button className="pf-btn sm" onClick={onClose}>Close</button></div>
  const save = async (i: number) => {
    const o = a.options![i]
    setSaving(o.name); setErr(null)
    try { const p = await createPortfolio(o.create_payload); navigate(`/portfolio/${p.id}`) } catch (e) { setErr(errorMessage(e)) } finally { setSaving(null) }
  }
  const c = a.current!
  return (
    <div className="pf-alt">
      <div className="pf-row" style={{ justifyContent: 'space-between' }}><b>Alternative weightings of the same holdings</b><button className="pf-btn sm" onClick={onClose}>Close</button></div>
      <div className="pf-scroll"><table className="pf-table">
        <thead><tr><th>Weighting</th><th>Top weight</th><th>Effective holdings</th><th>Annual return*</th><th>Volatility</th><th>Max drawdown</th><th /></tr></thead>
        <tbody>
          <tr><td><b>Current</b></td><td>{pct(c.top_weight, 0)}</td><td>{c.effective_holdings.toFixed(1)}</td><td>{pct(c.annual_return, 1)}</td><td>{pct(c.volatility, 1)}</td><td>{pct(c.max_drawdown, 1)}</td><td /></tr>
          {a.options!.map((o, i) => (
            <tr key={o.name} title={o.description}><td>{o.name}{a.lower_concentration === o.name && <span className="pf-tag"> LOWEST TOP WEIGHT</span>}</td><td>{pct(o.top_weight, 0)}</td><td>{o.effective_holdings.toFixed(1)}</td>
              <td>{pct(o.annual_return, 1)}</td><td>{pct(o.volatility, 1)}</td><td>{pct(o.max_drawdown, 1)}</td>
              <td><button className="pf-btn sm" disabled={saving !== null} onClick={() => save(i)}>{saving === o.name ? 'Saving…' : 'Save as mock portfolio'}</button></td></tr>
          ))}
        </tbody></table></div>
      <p className="pf-note">* Annualized mean of daily returns on the common history ({fdate(a.window?.start)} – {fdate(a.window?.end)}, {a.window?.days} days), constant weights. {a.method_note}</p>
      <p className="pf-note">{a.disclaimer}</p>
      {err && <ErrorBox message={err} />}
    </div>
  )
}

function AlertCard({ a }: { a: PortfolioAlert }) {
  const navigate = useNavigate()
  const [showAlt, setShowAlt] = useState(false)
  const act = (x: AlertAction) => {
    if (x.kind === 'view') navigate(`/portfolio/${a.portfolio_id}?tab=${encodeURIComponent(x.tab ?? 'Metrics')}`)
    else setShowAlt(true)
  }
  return (
    <div className={`pf-alert pf-alert-${a.severity}`}>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <b className="pf-alert-title">{a.title}</b>
        <span><span className={`pf-sev pf-sev-${a.severity}`}>{a.severity.toUpperCase()}</span> <Link to={`/portfolio/${a.portfolio_id}`} className="pf-dim">{a.portfolio_name}</Link></span>
      </div>
      <div className="pf-alert-grid">
        <div><h4>What changed</h4>{a.what_changed.map((l, i) => <div key={i}>{l}</div>)}
          {a.headlines?.map((h, i) => <div key={i} style={{ fontSize: 12 }}><a href={h.url} target="_blank" rel="noreferrer">{h.headline}</a> <span className="pf-dim">· {h.source}</span></div>)}</div>
        <div><h4>Why it matters</h4><div>{a.why_it_matters}</div><div className="pf-dim" style={{ fontSize: 11, marginTop: 6 }}>Rule: {a.rule}</div></div>
        <div><h4>What can I explore</h4><div className="pf-actions">{a.explore.filter((x) => x.kind !== 'stress').map((x) => <button key={x.label} className="pf-btn sm" onClick={() => act(x)}>{x.label}</button>)}</div></div>
      </div>
      {showAlt && <Alternative portfolioId={a.portfolio_id} onClose={() => setShowAlt(false)} />}
    </div>
  )
}

export function PlannerPage({ alertsOnly = false }: { alertsOnly?: boolean }) {
  const planner = useAsync<PlannerResult>(getPlanner, [])
  useEffect(() => {
    const t = window.setInterval(() => planner.reload(), 120000)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  if (planner.loading && !planner.data) return <Loading what="Examining your portfolios" />
  if (planner.error || !planner.data) return <ErrorBox message={planner.error ?? 'Unavailable'} retry={planner.reload} />
  const d = planner.data
  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <div><h1 className="pf-h1">{alertsOnly ? 'Alerts' : 'Portfolio planner'}</h1>
          <p className="pf-sub">{alertsOnly ? 'Materially relevant conditions across your portfolios.' : 'The system continuously examines each saved portfolio and surfaces only measurable, material conditions — with analyses you can run next. You decide.'}</p></div>
        <button className="pf-btn" onClick={planner.reload}>Re-examine</button>
      </div>
      <div className="pf-banner" style={{ borderColor: 'var(--pf-line)', background: 'var(--pf-panel)', color: 'var(--pf-dim)' }}>{d.materiality_note} {d.disclaimer}</div>
      {d.alerts.length === 0 ? <div className="pf-empty">Nothing material to flag across {d.portfolios.length} portfolio{d.portfolios.length !== 1 ? 's' : ''}. Checks run: concentration, sector exposure, correlation, drawdown, benchmark, volatility, underperformance streaks and news.</div>
        : d.alerts.map((a) => <AlertCard key={a.id} a={a} />)}
      {!alertsOnly && (
        <Card title="What was examined">
          {d.portfolios.map((p) => (
            <details key={p.id} style={{ marginBottom: 8 }}>
              <summary style={{ cursor: 'pointer' }}><Link to={`/portfolio/${p.id}`}>{p.name}</Link> <span className="pf-dim">— {p.status === 'ok' ? `${p.alerts} alert${p.alerts !== 1 ? 's' : ''}` : `unavailable: ${p.reason}`}</span></summary>
              <table className="pf-table" style={{ marginTop: 6 }}><tbody>{p.checks.map((c) => (
                <tr key={c.key}><td>{label(c.key)}</td><td style={{ textAlign: 'left', whiteSpace: 'normal' }} className="pf-dim">{c.evaluated ? c.rule : `not evaluated — ${c.reason}`}</td><td className={c.triggered ? 'pf-neg' : 'pf-dim'}>{c.evaluated ? (c.triggered ? 'ALERT' : 'clear') : 'n/a'}</td></tr>
              ))}</tbody></table>
            </details>
          ))}
        </Card>
      )}
    </>
  )
}
