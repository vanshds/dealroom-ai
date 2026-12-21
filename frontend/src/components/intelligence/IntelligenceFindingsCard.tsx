import { Card } from '../ui/Card'
import type { IntelligenceFindingRef } from '../../types/dealIntelligence'
import { CitationBlock, label, SeverityBadge, StrengthBadge } from './shared'

/** Findings from the AI investigation, shown next to a generated deliverable (Analyst / Memo / IC Materials). */
export function IntelligenceFindingsCard({ findings, title = 'AI Investigation Findings' }: { findings?: IntelligenceFindingRef[]; title?: string }) {
  if (!findings || findings.length === 0) return null
  return (
    <Card title={`${title} (${findings.length})`}>
      <p className="intel-muted intel-small">
        From the Autonomous DD Investigator and Deal Truth for this deal — each item is evidence-backed or computed from deterministic data. See the
        Investigation tab for the full evidence, exposure and step log.
      </p>
      {findings.map((f) => (
        <article key={f.finding_id} className={`intel-finding intel-finding-${f.severity}`}>
          <div className="intel-finding-head">
            <SeverityBadge severity={f.severity} />
            <StrengthBadge strength={f.evidence_strength} />
            <span className="intel-chip">{label(f.category)}</span>
          </div>
          <h4>{f.title}</h4>
          <CitationBlock title="Evidence" citations={f.citations} />
          {f.follow_up_questions.length > 0 && <ul className="intel-list">{f.follow_up_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>}
        </article>
      ))}
    </Card>
  )
}
