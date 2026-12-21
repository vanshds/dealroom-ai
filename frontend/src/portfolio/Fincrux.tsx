import { useState } from 'react'
import { postJson, request } from '../lib/api/client'
import { errorMessage } from '../lib/api/portfolio'
import { fdate } from './format'
import { Card, useAsync } from './ui'

interface State { configured: boolean; limit: number; left: number; result: { on: string; data: Record<string, unknown> } | null }

const words = (k: string) => k.replace(/_/g, ' ').replace('quaterly', 'quarterly').replace(/^./, (c) => c.toUpperCase())
const text = (v: unknown) => (v === null || v === undefined ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v))

/** The layout of Fincrux's lists is not documented, so each is shown with whatever columns it arrives with. */
function Block({ value }: { value: unknown }) {
  if (Array.isArray(value) && value.length && typeof value[0] === 'object' && value[0]) {
    const cols = [...new Set(value.flatMap((r) => Object.keys(r as object)))]
    return (
      <div className="pf-scroll"><table className="pf-table">
        <thead><tr>{cols.map((c) => <th key={c}>{words(c)}</th>)}</tr></thead>
        <tbody>{value.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c}>{text((r as Record<string, unknown>)[c])}</td>)}</tr>)}</tbody>
      </table></div>
    )
  }
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return (
      <div className="pf-scroll"><table className="pf-table"><tbody>
        {Object.entries(value).map(([k, v]) => <tr key={k}><td style={{ textAlign: 'left' }}>{words(k)}</td><td>{typeof v === 'object' && v ? <Block value={v} /> : text(v)}</td></tr>)}
      </tbody></table></div>
    )
  }
  return <p style={{ whiteSpace: 'pre-wrap' }}>{Array.isArray(value) ? value.map(text).join(', ') : text(value)}</p>
}

/** Opt-in extra data: nothing is requested until the box is ticked and the button pressed. */
export function Fincrux({ symbol }: { symbol: string }) {
  const url = `/api/v1/portfolio/research/${encodeURIComponent(symbol)}/fincrux`
  const status = useAsync(() => request<State>(url), [symbol])
  const [use, setUse] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fetched, setFetched] = useState<State | null>(null)
  const state = fetched ?? status.data
  if (!/\.(NS|BO)$/i.test(symbol) || !state) return null
  const run = async () => {
    setBusy(true); setError(null)
    try { setFetched(await postJson<State>(url)) } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  const entries = state.result ? Object.entries(state.result.data).filter(([, v]) => v && !(Array.isArray(v) && !v.length)) : []
  return (
    <Card title="Extra data from Fincrux">
      {state.result ? (
        <>
          <p className="pf-note">Saved on {fdate(state.result.on)}; showing it again costs no request. {state.left} of {state.limit} requests left today.</p>
          {entries.map(([k, v]) => <details key={k} open={k === 'top_ratios'} style={{ marginBottom: 6 }}><summary><b>{words(k)}</b></summary><Block value={v} /></details>)}
        </>
      ) : !state.configured ? (
        <p className="pf-dim">Add <code>FINCRUX_API_KEY</code> to <code>backend/.env</code> and restart the API to use this.</p>
      ) : (
        <div className="pf-row">
          <label className="pf-combine"><input type="checkbox" checked={use} disabled={state.left === 0} onChange={(e) => setUse(e.target.checked)} /> Use my Fincrux key for this stock (uses 1 request)</label>
          <button type="button" className="pf-btn sm primary" disabled={!use || busy || state.left === 0} onClick={run}>{busy ? 'Fetching…' : 'Get data'}</button>
          <span className="pf-dim">{state.left} of {state.limit} left today</span>
        </div>
      )}
      {error && <p className="pf-neg">{error}</p>}
    </Card>
  )
}
