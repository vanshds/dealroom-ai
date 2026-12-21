import { Card } from '../ui/Card'
import type { DealKnowledge } from '../../types/dealIntelligence'
import { AIStateBadge, label, SeverityBadge } from './shared'

/** Overview card: what each AI system has found for this deal. A section that has not been run says so - it never shows a fake "0". */
export function IntelligenceSummary({ knowledge }: { knowledge: DealKnowledge | null | undefined }) {
  if (!knowledge) return null
  const { investigation, deal_truth, management, stress, memory } = knowledge
  return (
    <Card title="AI Intelligence">
      <div className="intel-grid-2">
        <div>
          <div className="intel-list-title">AI Investigation</div>
          {investigation ? (
            <>
              <p className="intel-small"><AIStateBadge state={investigation.state} /> {investigation.findings} findings · {investigation.unresolved} unresolved · {investigation.open_questions} open questions</p>
              <ul className="intel-list">
                {investigation.high_priority.length === 0 && <li className="intel-muted">No high-priority findings.</li>}
                {investigation.high_priority.map((f) => <li key={f.id}><SeverityBadge severity={f.severity} /> {f.title}</li>)}
              </ul>
            </>
          ) : <p className="intel-muted intel-small">Not run yet.</p>}
        </div>
        <div>
          <div className="intel-list-title">Deal Truth</div>
          {deal_truth ? (
            <>
              <p className="intel-small">{deal_truth.conflicting_claims} conflicting · {deal_truth.unsupported_claims} unsupported · {deal_truth.verified_claims} verified</p>
              <ul className="intel-list">
                {deal_truth.top_contradictions.length === 0 && <li className="intel-muted">No inconsistencies.</li>}
                {deal_truth.top_contradictions.map((c) => <li key={c.id}><SeverityBadge severity={c.severity} /> {label(c.metric)}: {c.sources.join(' | ')}</li>)}
              </ul>
            </>
          ) : <p className="intel-muted intel-small">Not run yet.</p>}
        </div>
        <div>
          <div className="intel-list-title">Management</div>
          {management ? (
            <p className="intel-small">{management.meetings} meeting(s) · {management.open_requests} open requests · {management.claims_requiring_verification} claims to verify · {management.new_risks} new risk statements</p>
          ) : <p className="intel-muted intel-small">No meetings processed yet.</p>}
        </div>
        <div>
          <div className="intel-list-title">Deal Stress</div>
          {stress ? (
            <>
              <p className="intel-small"><AIStateBadge state={stress.state} /> base EPS accretion {stress.base_eps_accretion_pp}%</p>
              <ul className="intel-list">
                {stress.top_sensitive.map((r) => <li key={r.variable}>{r.label}: {r.classification.toLowerCase()} ({r.swing_pp} pp)</li>)}
                {stress.breakpoints.map((b) => <li key={b.variable}>Breakpoint: {b.label.toLowerCase()} = {b.value}</li>)}
              </ul>
            </>
          ) : <p className="intel-muted intel-small">Not run yet.</p>}
        </div>
        <div>
          <div className="intel-list-title">Deal Memory</div>
          {memory && memory.similar_deals.length > 0 ? (
            <ul className="intel-list">
              {memory.similar_deals.map((d) => <li key={d.deal_id}>{d.deal_name} ({(d.similarity * 100).toFixed(0)}% similar)</li>)}
              {memory.patterns.map((p, i) => <li key={i}>{p}</li>)}
            </ul>
          ) : <p className="intel-muted intel-small">{memory?.captured ? 'Captured; no comparable shared history yet.' : 'No comparable history yet.'}</p>}
        </div>
      </div>
    </Card>
  )
}
