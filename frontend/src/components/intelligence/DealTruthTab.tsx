import { useEffect, useState } from 'react'
import { Card } from '../ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../ui/StateViews'
import { getDealTruth, listClaims, runDealTruth } from '../../lib/api/dealIntelligence'
import type { Claim, Contradiction, DealTruthDashboard } from '../../types/dealIntelligence'
import { AIStateNotice, CitationItem, formatClaimValue, SeverityBadge, Stat, label } from './shared'

const KIND_LABEL: Record<string, string> = {
  numeric: 'Numeric conflict',
  forecast: 'Forecast conflict',
  definition: 'Definition mismatch',
  date: 'Period/date conflict',
}

function ContradictionDetail({ contradiction }: { contradiction: Contradiction }) {
  return (
    <div>
      <p>
        <strong>{KIND_LABEL[contradiction.kind] ?? contradiction.kind}</strong> — {label(contradiction.metric)}
        {contradiction.period ? ` (${contradiction.period})` : ''}. DealRoom shows what disagrees; it does not decide which figure is correct.
      </p>
      <div className="intel-split">
        {contradiction.comparison.map((row) => (
          <div key={row.claim_id} className="intel-split-card">
            <div className="intel-muted">{row.source_type === 'database' ? 'Database (SEC / engines)' : row.source_type}</div>
            <div className="intel-big">{row.display}</div>
            <div><strong>{row.source}</strong></div>
            <div className="intel-muted">
              {row.period ?? 'period not stated'} · {row.claim_kind}{row.qualifier ? ` · ${label(row.qualifier)}` : ''}
            </div>
            {row.quote && <blockquote className="intel-small intel-muted">“{row.quote}”</blockquote>}
            {row.citation && (row.citation.document_id || row.citation.meeting_id) && (
              <ul className="intel-citation-list"><CitationItem citation={row.citation} /></ul>
            )}
          </div>
        ))}
      </div>
      {contradiction.implication && <p><strong>Potential implication:</strong> {contradiction.implication}</p>}
      {contradiction.follow_up_question && <p><strong>Follow-up:</strong> {contradiction.follow_up_question}</p>}
    </div>
  )
}

export function DealTruthTab({ dealId, onChanged }: { dealId: number; onChanged: () => void }) {
  const [dashboard, setDashboard] = useState<DealTruthDashboard | null>(null)
  const [claims, setClaims] = useState<Claim[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [statusFilter, setStatusFilter] = useState('')
  const [running, setRunning] = useState(false)
  const [useAi, setUseAi] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function reload(filter = statusFilter) {
    getDealTruth(dealId).then(setDashboard).catch(() => setError('Could not load Deal Truth.'))
    listClaims(dealId, filter || undefined).then(setClaims).catch(() => undefined)
  }

  useEffect(() => reload(), [dealId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function handleRun() {
    setRunning(true)
    setError(null)
    try {
      setDashboard(await runDealTruth(dealId, useAi))
      setClaims(await listClaims(dealId, statusFilter || undefined))
      setSelected(null)
      onChanged()
    } catch {
      setError('Deal Truth run failed.')
    } finally {
      setRunning(false)
    }
  }

  if (!dashboard) return error ? <ErrorState description={error} /> : <LoadingState label="Loading Deal Truth…" />

  const chosen = dashboard.contradictions.find((c) => c.id === selected) ?? null
  return (
    <div>
      <Card title="Deal Truth — what doesn't add up">
        <p className="intel-muted">
          Extracts normalised claims (value, unit, period, source, citation) from linked documents, saved scenarios, management meetings and the SEC/market
          database, then compares them. Different periods and different definitions are never mixed.
        </p>
        <div className="intel-toolbar">
          <label><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI-assisted claim finding (quotes verified verbatim)</label>
          <button className="intel-btn intel-btn-primary" onClick={handleRun} disabled={running}>{running ? 'Analysing…' : 'Run Deal Truth'}</button>
        </div>
        {error && <ErrorState description={error} />}
      </Card>

      <AIStateNotice state={dashboard.state} message={dashboard.message} />
      {(dashboard.extraction_notes ?? []).length > 0 && (
        <details className="intel-details">
          <summary>Table extraction notes ({dashboard.extraction_notes!.length})</summary>
          <ul className="intel-list">{dashboard.extraction_notes!.map((n, i) => <li key={i}>{n}</li>)}</ul>
          <p className="intel-muted intel-small">Rows listed as "not interpreted" were left out on purpose: DealRoom does not guess a table's scale or percent basis.</p>
        </details>
      )}
      <div className="intel-stats">
        <Stat label="Total claims" value={dashboard.total_claims} />
        <Stat label="Verified" value={dashboard.verified_claims} tone="good" />
        <Stat label="Conflicting" value={dashboard.conflicting_claims} tone={dashboard.conflicting_claims ? 'danger' : undefined} />
        <Stat label="Unsupported" value={dashboard.unsupported_claims} tone={dashboard.unsupported_claims ? 'warn' : undefined} />
        <Stat label="Stale" value={dashboard.stale_claims} />
        <Stat label="High-impact inconsistencies" value={dashboard.high_impact_inconsistencies} tone={dashboard.high_impact_inconsistencies ? 'danger' : undefined} />
      </div>

      <Card title={`Inconsistencies (${dashboard.contradictions.length})`}>
        {dashboard.contradictions.length === 0 ? (
          <EmptyState title={dashboard.total_claims ? 'No inconsistencies detected' : 'Not analysed yet'} description={dashboard.total_claims ? 'Claims that could be compared agree within tolerance.' : 'Run Deal Truth to extract and compare claims.'} />
        ) : (
          <table className="intel-table">
            <thead><tr><th>Severity</th><th>Metric</th><th>Type</th><th>Sources</th><th>Implication</th></tr></thead>
            <tbody>
              {dashboard.contradictions.map((c) => (
                <tr key={c.id} className={`intel-row-click ${selected === c.id ? 'intel-row-selected' : ''}`} onClick={() => setSelected(c.id)} tabIndex={0}
                    onKeyDown={(e) => e.key === 'Enter' && setSelected(c.id)}>
                  <td><SeverityBadge severity={c.severity} /></td>
                  <td>{label(c.metric)}{c.period ? ` · ${c.period}` : ''}</td>
                  <td>{KIND_LABEL[c.kind] ?? c.kind}</td>
                  <td>{c.comparison.map((r) => `${r.source.slice(0, 28)} → ${r.display}`).join(' | ')}</td>
                  <td className="intel-small">{c.implication}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {chosen && <Card title="Evidence on both sides"><ContradictionDetail contradiction={chosen} /></Card>}

      <Card
        title={`Claims (${claims.length})`}
        actions={
          <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); reload(e.target.value) }} aria-label="Filter claims by status">
            <option value="">All statuses</option>
            {['verified', 'conflicting', 'unsupported', 'stale'].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        }
      >
        {claims.length === 0 ? <EmptyState title="No claims" /> : (
          <table className="intel-table">
            <thead><tr><th>Status</th><th>Metric</th><th>Value</th><th>Period</th><th>Source</th><th>Quote</th></tr></thead>
            <tbody>
              {claims.map((c) => (
                <tr key={c.id}>
                  <td><span className={`intel-badge intel-class-${c.status === 'verified' ? 'low' : c.status === 'conflicting' ? 'high' : c.status === 'unsupported' ? 'medium' : 'unavailable'}`}>{c.status}</span></td>
                  <td>{label(c.metric)}</td>
                  <td>{formatClaimValue(c.value, c.unit)}</td>
                  <td>{c.period ?? '—'} <span className="intel-muted">{c.claim_kind}</span></td>
                  <td>{c.source_label}</td>
                  <td className="intel-small intel-muted">{c.text.slice(0, 140)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
