import { useEffect, useState } from 'react'
import { Card } from '../ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../ui/StateViews'
import { captureMemory, getSimilarDeals, listMemoryEntries, listOutcomes, recordOutcome } from '../../lib/api/dealIntelligence'
import type { MemoryEntry, MemoryOutcome, SimilarDealsResponse, UserAssumptionInput } from '../../types/dealIntelligence'
import { AIStateNotice, formatClaimValue, label, Stat } from './shared'

function ProfileList({ profile }: { profile: Record<string, string | number | null> }) {
  const entries = Object.entries(profile).filter(([, v]) => v != null)
  if (entries.length === 0) return <span className="intel-muted">No profile attributes available.</span>
  return <span className="intel-small">{entries.map(([k, v]) => <span key={k} className="intel-chip">{label(k)}: {typeof v === 'number' ? Number(v.toPrecision(4)).toLocaleString('en-US') : v}</span>)}</span>
}

export function MemoryTab({ dealId, onChanged }: { dealId: number; onChanged: () => void }) {
  const [similar, setSimilar] = useState<SimilarDealsResponse | null>(null)
  const [entries, setEntries] = useState<MemoryEntry[]>([])
  const [outcomes, setOutcomes] = useState<MemoryOutcome[]>([])
  const [error, setError] = useState<string | null>(null)
  const [share, setShare] = useState(false)
  const [assumptions, setAssumptions] = useState<UserAssumptionInput[]>([])
  const [draft, setDraft] = useState<UserAssumptionInput>({ category: '', value: '', unit: 'ratio', basis: '' })
  const [captureNote, setCaptureNote] = useState<string | null>(null)
  const [outcome, setOutcome] = useState({ category: 'synergy', metric: '', projected: '', actual: '', unit: 'usd', cause: '', shareable: false })
  const [busy, setBusy] = useState(false)

  function reload() {
    getSimilarDeals(dealId).then(setSimilar).catch(() => setError('Could not load Deal Memory.'))
    listMemoryEntries(dealId).then(setEntries).catch(() => undefined)
    listOutcomes(dealId).then(setOutcomes).catch(() => undefined)
  }
  useEffect(reload, [dealId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function capture() {
    setBusy(true)
    setError(null)
    try {
      const result = await captureMemory(dealId, share, assumptions)
      setCaptureNote(`Saved ${result.entries_written} memory entries (${Object.entries(result.by_kind).map(([k, n]) => `${n} ${k}`).join(', ')}); ${result.shareable ? 'shared with other deals' : 'private to this deal'}. ${result.semantic_indexing}.`)
      reload()
      onChanged()
    } catch {
      setError('Capture failed.')
    } finally {
      setBusy(false)
    }
  }

  async function addOutcome() {
    setError(null)
    try {
      await recordOutcome(dealId, { ...outcome, cause: outcome.cause || undefined })
      setOutcome({ ...outcome, metric: '', projected: '', actual: '', cause: '' })
      reload()
    } catch {
      setError('Could not record the outcome — check that projected and actual are numbers.')
    }
  }

  if (!similar) return error ? <ErrorState description={error} /> : <LoadingState label="Loading Deal Memory…" />

  return (
    <div>
      <Card title="Deal Memory — institutional intelligence">
        <p className="intel-muted">
          Captures this deal's profile, assumptions, findings and outcomes. Other deals can only see it if you share it. Historical patterns are descriptive
          evidence from the internal deal set — never proof that a current assumption is right. Nothing is fabricated: with no captured history there is nothing to compare.
        </p>
        <div className="intel-toolbar">
          <label><input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} /> Share with other deals (similar-deal retrieval)</label>
          <button className="intel-btn intel-btn-primary" onClick={capture} disabled={busy}>{busy ? 'Saving…' : entries.length ? 'Re-capture this deal' : 'Capture this deal'}</button>
        </div>
        <div className="intel-toolbar">
          <span className="intel-muted">Optional assumptions to remember:</span>
          <input type="text" placeholder="category (e.g. procurement_synergy)" value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })} aria-label="Assumption category" />
          <input type="text" size={6} placeholder="value" value={draft.value} onChange={(e) => setDraft({ ...draft, value: e.target.value })} aria-label="Assumption value" />
          <select value={draft.unit} onChange={(e) => setDraft({ ...draft, unit: e.target.value })} aria-label="Unit"><option value="ratio">ratio (0.15 = 15%)</option><option value="usd">USD</option><option value="count">count</option></select>
          <input type="text" placeholder="basis (e.g. addressable spend)" value={draft.basis} onChange={(e) => setDraft({ ...draft, basis: e.target.value })} aria-label="Basis" />
          <button className="intel-btn" disabled={!draft.category || !draft.value} onClick={() => { setAssumptions([...assumptions, draft]); setDraft({ category: '', value: '', unit: 'ratio', basis: '' }) }}>Add</button>
        </div>
        {assumptions.length > 0 && <ul className="intel-list">{assumptions.map((a, i) => <li key={i}>{label(a.category)} = {a.value} {a.unit}{a.basis ? ` of ${a.basis}` : ''}</li>)}</ul>}
        {captureNote && <div className="intel-notice" role="status">{captureNote}</div>}
        {error && <ErrorState description={error} />}
      </Card>

      <AIStateNotice state={similar.state} message={similar.message} />
      <div className="intel-stats">
        <Stat label="This deal's memory entries" value={entries.length} />
        <Stat label="Shared deals in memory" value={similar.deals_in_memory} />
        <Stat label="Similar deals" value={similar.similar_deals.length} />
        <Stat label="Recorded outcomes" value={outcomes.length} />
      </div>
      <p className="intel-muted intel-small">Semantic retrieval: {similar.semantic_retrieval}. Current deal profile: <ProfileList profile={similar.current_profile} /></p>

      {similar.similar_deals.length === 0 ? (
        <Card title="Similar historical deals"><EmptyState title="No comparable history yet" description={similar.message ?? 'Capture and share completed deals to build institutional memory.'} /></Card>
      ) : (
        <Card title={`Similar historical deals (${similar.similar_deals.length})`}>
          {similar.similar_deals.map((d) => (
            <div key={d.deal_id} className="intel-finding intel-finding-low">
              <div className="intel-finding-head"><strong>{d.deal_name}</strong><span className="intel-chip">similarity {(d.similarity * 100).toFixed(0)}%</span><span className="intel-muted">matched on: {d.matched_on.map(label).join(', ') || 'none'}</span></div>
              <ProfileList profile={d.profile} />
              {d.outcomes.length > 0 && <ul className="intel-list">{d.outcomes.map((o) => <li key={o.id}>{o.metric}: projected {formatClaimValue(o.projected, o.unit)} → actual {formatClaimValue(o.actual, o.unit)}{o.variance_percent != null ? ` (${(Number(o.variance_percent) * 100).toFixed(0)}%)` : ''}{o.cause ? ` — ${o.cause}` : ''}</li>)}</ul>}
            </div>
          ))}
        </Card>
      )}

      {similar.patterns.length > 0 && (
        <Card title="Historical patterns (descriptive only)">
          {similar.patterns.map((p) => (
            <div key={p.category} className="intel-split-card" style={{ marginBottom: 8 }}>
              <p>{p.statement}</p>
              {p.current_value && <p className="intel-small">This deal's recorded assumption: {p.unit === 'ratio' ? `${(Number(p.current_value) * 100).toFixed(0)}%` : p.current_value}</p>}
              <p className="intel-muted intel-small">{p.caveat}</p>
            </div>
          ))}
        </Card>
      )}
      {similar.lessons.length > 0 && <Card title="Lessons from recorded outcomes"><ul className="intel-list">{similar.lessons.map((l, i) => <li key={i}>{l}</li>)}</ul></Card>}

      <Card title="Projected vs actual outcomes">
        <div className="intel-toolbar">
          <input type="text" placeholder="category" size={10} value={outcome.category} onChange={(e) => setOutcome({ ...outcome, category: e.target.value })} aria-label="Outcome category" />
          <input type="text" placeholder="metric (e.g. Run-rate synergy)" value={outcome.metric} onChange={(e) => setOutcome({ ...outcome, metric: e.target.value })} aria-label="Outcome metric" />
          <input type="text" size={10} placeholder="projected" value={outcome.projected} onChange={(e) => setOutcome({ ...outcome, projected: e.target.value })} aria-label="Projected" />
          <input type="text" size={10} placeholder="actual" value={outcome.actual} onChange={(e) => setOutcome({ ...outcome, actual: e.target.value })} aria-label="Actual" />
          <input type="text" placeholder="cause, if known" value={outcome.cause} onChange={(e) => setOutcome({ ...outcome, cause: e.target.value })} aria-label="Cause" />
          <label><input type="checkbox" checked={outcome.shareable} onChange={(e) => setOutcome({ ...outcome, shareable: e.target.checked })} /> shareable</label>
          <button className="intel-btn" disabled={!outcome.metric || !outcome.projected || !outcome.actual} onClick={addOutcome}>Record outcome</button>
        </div>
        {outcomes.length === 0 ? <EmptyState title="No outcomes recorded" /> : (
          <table className="intel-table">
            <thead><tr><th>Category</th><th>Metric</th><th>Projected</th><th>Actual</th><th>Variance</th><th>Cause</th></tr></thead>
            <tbody>{outcomes.map((o) => (
              <tr key={o.id}><td>{label(o.category)}</td><td>{o.metric}</td><td>{formatClaimValue(o.projected, o.unit)}</td><td>{formatClaimValue(o.actual, o.unit)}</td>
                <td>{formatClaimValue(o.variance, o.unit)}{o.variance_percent != null ? ` (${(Number(o.variance_percent) * 100).toFixed(1)}%)` : ''}</td><td>{o.cause ?? '—'}</td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>

      {entries.length > 0 && (
        <Card title={`This deal's stored memory (${entries.length})`}>
          <ul className="intel-list">{entries.map((e) => <li key={e.id}><span className="intel-chip">{e.kind}</span> {e.title}</li>)}</ul>
        </Card>
      )}
    </div>
  )
}
