import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { createPortfolio, errorMessage, getPortfolio, searchSecurities, updatePortfolio, type HoldingInput, type PortfolioInput, type SecurityHit } from '../lib/api/portfolio'
import { HBars } from './charts'
import { money, pct } from './format'
import { Card, ErrorBox, Loading } from './ui'

interface Row extends HoldingInput { name?: string }

const today = () => new Date().toISOString().slice(0, 10)

function SymbolSearch({ market, onPick, onResearch }: { market: string; onPick: (h: SecurityHit) => void; onResearch: (h: SecurityHit) => void }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SecurityHit[]>([])
  const [err, setErr] = useState<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => {
    window.clearTimeout(timer.current)
    if (q.trim().length < 2) { setHits([]); return }
    timer.current = window.setTimeout(() => {
      searchSecurities(q.trim(), market).then((r) => { setHits(r.results); setErr(null) }).catch((e) => setErr(errorMessage(e)))
    }, 300)
    return () => window.clearTimeout(timer.current)
  }, [q, market])
  return (
    <div className="pf-search">
      <input className="pf-input" placeholder="Search a stock or ETF — e.g. Amazon, RELIANCE, TCS" value={q} onChange={(e) => setQ(e.target.value)} />
      {err && <div className="pf-note pf-neg">{err}</div>}
      {hits.length > 0 && (
        <div className="pf-hits">
          {hits.map((h) => (
            <div key={h.symbol} className="pf-hit" style={{ cursor: 'default' }}>
              <span><b>{h.symbol}</b> {h.name} <span className="pf-dim">{h.exchange ?? ''} · {h.currency}{h.sector ? ` · ${h.sector}` : ''}</span></span>
              <span className="pf-row" style={{ gap: 6, flexWrap: 'nowrap' }}>
                <button className="pf-btn sm" onClick={() => { onResearch(h); setQ(''); setHits([]) }}>EQUITY RESEARCH</button>
                <button className="pf-btn sm primary" onClick={() => { onPick(h); setQ(''); setHits([]) }}>ADD TO PORTFOLIO</button>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function PortfolioEditorPage() {
  const { id } = useParams()
  const editing = id !== undefined
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const draftKey = `pf:draft:${editing ? id : 'new'}`
  const [name, setName] = useState('')
  const [market, setMarket] = useState<'US' | 'IN' | 'MIXED'>('US')
  const [currency, setCurrency] = useState('USD')
  const [start, setStart] = useState('')
  const [initial, setInitial] = useState('1000000')
  const [mode, setMode] = useState<'real' | 'mock'>('real')
  const [notes, setNotes] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [warnings, setWarnings] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(editing)

  // Returning from an equity-research page: restore the unsaved form, then add the researched security
  useEffect(() => {
    const add = params.get('add')
    let draft: { name: string; market: 'US' | 'IN' | 'MIXED'; currency: string; start: string; initial: string; mode: 'real' | 'mock'; notes: string; rows: Row[] } | null = null
    try { const raw = sessionStorage.getItem(draftKey); draft = raw ? JSON.parse(raw) : null } catch { draft = null }
    if (draft && (add || params.get('restore'))) {
      setName(draft.name); setMarket(draft.market); setCurrency(draft.currency); setStart(draft.start); setInitial(draft.initial); setMode(draft.mode); setNotes(draft.notes)
      setRows(add && !draft.rows.some((r) => r.symbol === add) ? [...draft.rows, { symbol: add, name: params.get('addName') ?? undefined, mode: 'percent', value: 0 }] : draft.rows)
      setLoading(false)
    } else if (add) {
      setRows([{ symbol: add, name: params.get('addName') ?? undefined, mode: 'percent', value: 0 }])
    }
    if (add) { setParams({}, { replace: true }) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const openResearch = (h: SecurityHit) => {
    try { sessionStorage.setItem(draftKey, JSON.stringify({ name, market, currency, start, initial, mode, notes, rows })) } catch { /* the draft is a convenience only */ }
    navigate(`/portfolio/research/${encodeURIComponent(h.symbol)}?return=${encodeURIComponent(editing ? `/portfolio/${id}/edit` : '/portfolio/new')}`)
  }

  useEffect(() => {
    if (!editing || params.get('add')) return
    getPortfolio(Number(id)).then((p) => {
      setName(p.name); setMarket(p.market as 'US' | 'IN' | 'MIXED'); setCurrency(p.base_currency); setStart(p.start_date); setInitial(String(p.initial_value)); setMode(p.mode); setNotes(p.notes ?? '')
      setRows(p.holdings.map((h) => ({ symbol: h.symbol, name: h.name, mode: h.mode as Row['mode'], value: h.value, purchase_price: h.purchase_price, purchase_date: h.purchase_date })))
    }).catch((e) => setError(errorMessage(e))).finally(() => setLoading(false))
  }, [editing, id])

  const setMarketAndCurrency = (m: 'US' | 'IN' | 'MIXED') => { setMarket(m); if (m === 'IN') setCurrency('INR'); else if (m === 'US') setCurrency('USD') }
  const add = (h: SecurityHit) => { if (!rows.some((r) => r.symbol === h.symbol)) setRows([...rows, { symbol: h.symbol, name: h.name, mode: 'percent', value: 0 }]) }
  const patch = (i: number, p: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...p } : r)))
  const initialNum = Number(initial) || 0

  const weightOf = (r: Row) => (r.mode === 'percent' ? r.value / 100 : r.mode === 'amount' && initialNum ? r.value / initialNum : null)
  const preview = rows.map((r) => ({ name: r.symbol, value: weightOf(r) ?? 0 })).filter((r) => r.value > 0)
  const known = rows.every((r) => r.mode !== 'quantity')
  const total = rows.reduce((s, r) => s + (weightOf(r) ?? 0), 0)

  const submit = async () => {
    setError(null); setWarnings([]); setBusy(true)
    const body: PortfolioInput = {
      name: name.trim(), market, base_currency: currency, start_date: start, initial_value: initialNum, mode, notes: notes || null,
      holdings: rows.map((r) => ({ symbol: r.symbol, mode: r.mode, value: Number(r.value), purchase_price: r.mode === 'quantity' ? r.purchase_price || null : null, purchase_date: r.purchase_date || null })),
    }
    try {
      const saved = editing ? await updatePortfolio(Number(id), body) : await createPortfolio(body)
      const w = (saved.warnings ?? []).map((x) => x.message ?? '').filter(Boolean)
      if (w.length) { setWarnings(w) }
      navigate(`/portfolio/${saved.id}`)
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  if (loading) return <Loading what="Loading portfolio" />
  const valid = name.trim() && start && initialNum > 0 && rows.length > 0 && rows.every((r) => r.value > 0)
  return (
    <>
      <h1 className="pf-h1">{editing ? 'Edit portfolio' : 'New portfolio'}</h1>
      <p className="pf-sub">Give it a name and a start date, then add your stocks below. Fields marked * are needed.</p>
      {error && <ErrorBox message={error} />}
      {warnings.map((w, i) => <div key={i} className="pf-banner">{w}</div>)}
      <div className="pf-grid2">
        <Card title="1. Basics">
          <div className="pf-row" style={{ alignItems: 'flex-end' }}>
            <div className="pf-field" style={{ flexBasis: '100%' }}><label>Name *</label><input className="pf-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Big-tech 2022" /></div>
            <div className="pf-field"><label>Country</label><select className="pf-select" value={market} onChange={(e) => setMarketAndCurrency(e.target.value as 'US' | 'IN' | 'MIXED')}><option value="US">US stocks</option><option value="IN">Indian stocks</option><option value="MIXED">Both</option></select></div>
            <div className="pf-field"><label>Currency</label><select className="pf-select" value={currency} onChange={(e) => setCurrency(e.target.value)}><option>USD</option><option>INR</option></select></div>
            <div className="pf-field"><label>Date you invest *</label><input className="pf-input" type="date" max={today()} value={start} onChange={(e) => setStart(e.target.value)} /></div>
            <div className="pf-field"><label>Total money ({currency}) *</label><input className="pf-input" inputMode="decimal" value={initial} onChange={(e) => setInitial(e.target.value.replace(/[^0-9.]/g, ''))} /></div>
            <div className="pf-field" style={{ flexBasis: '100%' }}><label>Notes (optional)</label><textarea className="pf-textarea" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}><input type="checkbox" checked={mode === 'mock'} onChange={(e) => setMode(e.target.checked ? 'mock' : 'real')} />
              This is just practice (no real money)</label>
          </div>
        </Card>
        <Card title="How your money is split">
          {preview.length === 0 ? <div className="pf-dim">Add stocks below to see the split.</div> : <HBars rows={preview} format={(v) => pct(v, 1)} />}
          {rows.length > 0 && known && <div className={Math.abs(total - 1) > 0.005 ? 'pf-neg pf-note' : 'pf-note'}>Allocated {pct(total, 1)} of {money(initialNum, currency)}{Math.abs(total - 1) > 0.005 && ' — needs to add up to 100%'}</div>}
          {!known && <div className="pf-note">Quantity holdings are valued at the real price on their purchase date when saved.</div>}
        </Card>
      </div>
      <Card title="2. Add your stocks *">
        <p className="pf-note" style={{ marginTop: 0 }}>Search a company, click it, then type how much goes into it. The percentages must add up to 100.</p>
        <SymbolSearch market={market} onPick={add} onResearch={openResearch} />
        {rows.length > 0 && (
          <div className="pf-scroll" style={{ marginTop: 12 }}>
            <table className="pf-table">
              <thead><tr><th>Stock</th><th>Enter as</th><th>How much</th><th>Price paid (shares only)</th><th>Buy date (optional)</th><th /></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.symbol}>
                    <td><b>{r.symbol}</b> <span className="pf-dim">{r.name}</span></td>
                    <td><select className="pf-select" value={r.mode} onChange={(e) => patch(i, { mode: e.target.value as Row['mode'] })}><option value="percent">Percent</option><option value="amount">Amount ({currency})</option><option value="quantity">Number of shares</option></select></td>
                    <td><input className="pf-input" style={{ minWidth: 100 }} inputMode="decimal" value={r.value || ''} onChange={(e) => patch(i, { value: Number(e.target.value.replace(/[^0-9.]/g, '')) })} /></td>
                    <td><input className="pf-input" disabled={r.mode !== 'quantity'} inputMode="decimal" placeholder="optional" value={r.purchase_price ?? ''} onChange={(e) => patch(i, { purchase_price: Number(e.target.value) || null })} /></td>
                    <td><input className="pf-input" type="date" max={today()} value={r.purchase_date ?? ''} onChange={(e) => patch(i, { purchase_date: e.target.value || null })} /></td>
                    <td><button className="pf-btn sm danger" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <div className="pf-row" style={{ marginTop: 14 }}>
        <button className="pf-btn primary" disabled={!valid || busy} onClick={submit}>{busy ? 'Checking prices…' : editing ? 'Save changes' : 'Create portfolio'}</button>
        <button className="pf-btn" onClick={() => navigate(-1)}>Cancel</button>
      </div>
    </>
  )
}
