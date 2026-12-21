import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { createFromLibrary, getLibrary, type LibraryEntry } from '../lib/api/portfolioAlgo'
import { errorMessage, listPortfolios } from '../lib/api/portfolio'
import { Card, ErrorBox, Loading, useAsync } from './ui'

function Entry({ e, universes, portfolios }: { e: LibraryEntry; universes: { key: string; label: string }[]; portfolios: { id: number; name: string; holdings: number }[] }) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [where, setWhere] = useState('sp500')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const go = async () => {
    setBusy(true); setErr(null)
    try {
      const body = where.startsWith('pf:') ? { universe: 'custom', portfolio_id: Number(where.slice(3)) } : { universe: where, limit: 30 }
      const s = await createFromLibrary(e.key, body)
      navigate(`/portfolio/algo/${s.id}`)
    } catch (x) { setErr(errorMessage(x)) } finally { setBusy(false) }
  }
  return (
    <Card title={`${e.name}`}>
      <div className="pf-row" style={{ marginBottom: 6 }}><span className="pf-tag">{e.family.toUpperCase()}</span><span className="pf-tag">{e.difficulty.toUpperCase()}</span>{e.needs_fundamentals && <span className="pf-tag mock">NEEDS COMPANY FINANCIALS</span>}</div>
      <p style={{ marginTop: 0 }}>{e.summary}</p>
      <button className="pf-btn sm" onClick={() => setOpen(!open)}>{open ? 'Hide the lesson' : 'Read the lesson'}</button>
      {open && (
        <div style={{ marginTop: 10 }}>
          <div className="pf-sent-label">How it works</div><p>{e.explain}</p>
          <div className="pf-sent-label">What it tries to exploit</div><p>{e.exploits}</p>
          <div className="pf-sent-label">How it fails</div><p>{e.fails}</p>
          <div className="pf-sent-label">The exact rules</div><ul className="pf-ul">{e.rules.map((r, i) => <li key={i}>{r}</li>)}</ul>
          <div className="pf-sent-label">What to look at in the results</div><ul className="pf-ul">{e.look_for.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
      )}
      <div className="pf-row" style={{ marginTop: 12, alignItems: 'flex-end' }}>
        <div className="pf-field" style={{ minWidth: 220 }}><label>Try it on</label>
          <select className="pf-select" value={where} onChange={(ev) => setWhere(ev.target.value)}>
            {universes.map((u) => <option key={u.key} value={u.key}>{u.label} (30 stocks, quick)</option>)}
            {portfolios.map((p) => <option key={p.id} value={`pf:${p.id}`} disabled={p.holdings < 2}>My portfolio: {p.name}</option>)}
          </select></div>
        <button className="pf-btn primary" disabled={busy} onClick={go}>{busy ? 'Creating…' : 'Try it'}</button>
      </div>
      {err && <ErrorBox message={err} />}
    </Card>
  )
}

export function AlgoLibrary() {
  const lib = useAsync(getLibrary, [])
  const pf = useAsync(listPortfolios, [])
  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <div><h1 className="pf-h1">Strategy library</h1>
          <p className="pf-sub">Classic quantitative rules, explained in plain language. Pick one, try it on an index or on your own portfolio, and the lab backtests it and runs the unseen-data test straight away. None of these is a recommendation: the tests show what the history supports, and often that is "not much".</p></div>
        <Link className="pf-btn" to="/portfolio/algo">← Algorithm Lab</Link>
      </div>
      {lib.loading ? <Loading what="Loading the library" /> : lib.error || !lib.data ? <ErrorBox message={lib.error ?? 'Unavailable'} retry={lib.reload} /> : (
        <div className="pf-grid2">{lib.data.strategies.map((e) => <Entry key={e.key} e={e} universes={lib.data!.universes} portfolios={(pf.data?.portfolios ?? []).map((p) => ({ id: p.id, name: p.name, holdings: p.holdings }))} />)}</div>
      )}
      {lib.data && <p className="pf-note">{lib.data.note} Index universes use today's constituents, so results carry a survivorship-bias warning.</p>}
    </>
  )
}
