import { useEffect, useMemo, useState } from 'react'
import { Card } from '../ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../ui/StateViews'
import { formatCurrencyCompact } from '../../lib/financialFormat'
import {
  getInvestigation,
  listInvestigations,
  runInvestigation,
  updateFindingStatus,
} from '../../lib/api/dealIntelligence'
import {
  INVESTIGATION_CATEGORIES,
  type Finding,
  type InvestigationDetail,
  type InvestigationStep,
} from '../../types/dealIntelligence'
import { AIStateBadge, AIStateNotice, CitationBlock, SeverityBadge, Stat, StrengthBadge, label } from './shared'

function ExposureBox({ exposure }: { exposure: NonNullable<Finding['financial_exposure']> }) {
  // `display` is formatted by the backend's shared formatter; fall back to the compact formatter for older rows.
  const shown = exposure.display ?? (exposure.amount != null ? formatCurrencyCompact(String(exposure.amount)) : exposure.value != null ? String(exposure.value) : 'see basis')
  return (
    <div className="intel-exposure">
      <strong>Financial exposure ({label(String(exposure.type ?? 'exposure'))}):</strong>{' '}
      {shown}
      {exposure.calculation && <div className="intel-muted">{exposure.calculation}</div>}
      {exposure.basis && <div className="intel-muted">{exposure.basis}</div>}
    </div>
  )
}

function FindingCard({ finding, onStatus }: { finding: Finding; onStatus: (status: Finding['status']) => void }) {
  return (
    <article className={`intel-finding intel-finding-${finding.severity} ${finding.status === 'dismissed' ? 'intel-finding-dismissed' : ''}`}>
      <div className="intel-finding-head">
        <SeverityBadge severity={finding.severity} />
        <StrengthBadge strength={finding.evidence_strength} />
        <span className="intel-chip">{label(finding.category)}</span>
        <span className="intel-chip">{label(finding.origin)}</span>
        {finding.status !== 'open' && <span className="intel-chip">{finding.status}</span>}
      </div>
      <h4>{finding.title}</h4>
      <p>{finding.description}</p>
      {finding.affected_metric && <div className="intel-muted">Affected metric: {label(finding.affected_metric)}</div>}
      {finding.financial_exposure && <ExposureBox exposure={finding.financial_exposure} />}
      <CitationBlock title="Supporting evidence" citations={finding.supporting_citations} />
      <CitationBlock title="Contradictory evidence" citations={finding.contradictory_citations} />
      {finding.missing_information.length > 0 && (
        <>
          <div className="intel-list-title">Missing information</div>
          <ul className="intel-list">{finding.missing_information.map((m, i) => <li key={i}>{m}</li>)}</ul>
        </>
      )}
      {finding.follow_up_questions.length > 0 && (
        <>
          <div className="intel-list-title">Follow-up questions</div>
          <ul className="intel-list">{finding.follow_up_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
        </>
      )}
      <div className="intel-actions">
        {finding.status !== 'confirmed' && <button className="intel-btn" onClick={() => onStatus('confirmed')}>Confirm</button>}
        {finding.status !== 'dismissed' && <button className="intel-btn" onClick={() => onStatus('dismissed')}>Dismiss</button>}
        {finding.status !== 'open' && <button className="intel-btn" onClick={() => onStatus('open')}>Reopen</button>}
      </div>
    </article>
  )
}

function StepTimeline({ steps }: { steps: InvestigationStep[] }) {
  const byIteration = useMemo(() => {
    const map = new Map<number, InvestigationStep[]>()
    steps.forEach((s) => map.set(s.iteration, [...(map.get(s.iteration) ?? []), s]))
    return [...map.entries()].sort((a, b) => a[0] - b[0])
  }, [steps])
  return (
    <div>
      {byIteration.map(([iteration, items]) => (
        <div key={iteration}>
          <div className="intel-iteration">Iteration {iteration}</div>
          <ul className="intel-timeline">
            {items.map((s) => (
              <li key={s.id}>
                <span className="intel-phase">{s.phase}</span>
                <span>
                  {s.description}
                  {s.category && <span className="intel-chip">{label(s.category)}</span>}
                </span>
                {s.state !== 'COMPLETED' ? <AIStateBadge state={s.state} /> : <span />}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

export function InvestigationTab({ dealId, onChanged }: { dealId: number; onChanged: () => void }) {
  const [current, setCurrent] = useState<InvestigationDetail | null>(null)
  const [runs, setRuns] = useState<{ id: number; state: string; created_at: string }[]>([])
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [iterations, setIterations] = useState(2)
  const [useAi, setUseAi] = useState(true)
  const [categories, setCategories] = useState<string[]>([])
  const [categoryFilter, setCategoryFilter] = useState('all')
  const [highOnly, setHighOnly] = useState(false)

  useEffect(() => {
    listInvestigations(dealId)
      .then(async (list) => {
        const real = list.filter((r) => (r.config as { kind?: string }).kind !== 'meeting_import')
        setRuns(real)
        if (real[0]) setCurrent(await getInvestigation(dealId, real[0].id))
      })
      .catch(() => setError('Could not load investigations.'))
      .finally(() => setLoading(false))
  }, [dealId])

  async function handleRun() {
    setRunning(true)
    setError(null)
    try {
      const result = await runInvestigation(dealId, { categories: categories.length ? categories : null, max_iterations: iterations, use_llm: useAi })
      setCurrent(result)
      setRuns((prev) => [result, ...prev])
      onChanged()
    } catch {
      setError('The investigation request failed.')
    } finally {
      setRunning(false)
    }
  }

  async function selectRun(id: number) {
    setCurrent(await getInvestigation(dealId, id))
  }

  async function setStatus(finding: Finding, status: Finding['status']) {
    const updated = await updateFindingStatus(dealId, finding.id, status)
    setCurrent((prev) => prev && { ...prev, findings: prev.findings.map((f) => (f.id === updated.id ? updated : f)) })
    onChanged()
  }

  if (loading) return <LoadingState label="Loading investigations…" />

  const findings = current?.findings ?? []
  const visible = findings
    .filter((f) => categoryFilter === 'all' || f.category === categoryFilter)
    .filter((f) => !highOnly || f.severity === 'critical' || f.severity === 'high')
  const exposures = findings.filter((f) => f.financial_exposure).length
  const summary = current?.summary

  return (
    <div>
      <Card title="Autonomous DD Investigator">
        <p className="intel-muted">
          Plans hypotheses, searches this deal's linked documents, cross-checks against Deal Truth and the deterministic financial
          data, challenges its own findings, and records every step. Findings need real citations; exposure is calculated from database
          figures only — never an AI estimate or probability.
        </p>
        <div className="intel-toolbar">
          <label>
            Iterations
            <select value={iterations} onChange={(e) => setIterations(Number(e.target.value))}>
              {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> Use AI for free-text assessment</label>
          <button className="intel-btn intel-btn-primary" onClick={handleRun} disabled={running}>{running ? 'Investigating…' : 'Run investigation'}</button>
          {runs.length > 1 && (
            <label>
              Run
              <select value={current?.id} onChange={(e) => selectRun(Number(e.target.value))}>
                {runs.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.state}</option>)}
              </select>
            </label>
          )}
        </div>
        <div className="intel-toolbar">
          <span className="intel-muted">Categories (none selected = all):</span>
          {INVESTIGATION_CATEGORIES.map((c) => (
            <label key={c}>
              <input
                type="checkbox"
                checked={categories.includes(c)}
                onChange={(e) => setCategories((prev) => (e.target.checked ? [...prev, c] : prev.filter((x) => x !== c)))}
              />
              {label(c)}
            </label>
          ))}
        </div>
        {error && <ErrorState description={error} />}
      </Card>

      {running && <LoadingState label="Running the investigation loop…" />}

      {!running && !current && <EmptyState title="No investigation yet" description="Run the investigator to generate evidence-backed findings for this deal." />}

      {!running && current && (
        <>
          <AIStateNotice state={current.state} error={current.error} />
          <div className="intel-stats">
            <Stat label="Findings" value={summary?.findings ?? 0} />
            <Stat label="High priority" value={summary?.high_priority ?? 0} tone={(summary?.high_priority ?? 0) > 0 ? 'danger' : undefined} />
            <Stat label="Evidence-backed" value={summary?.evidence_backed ?? 0} tone="good" />
            <Stat label="Contradictions" value={summary?.contradictions ?? 0} tone={(summary?.contradictions ?? 0) > 0 ? 'warn' : undefined} />
            <Stat label="Missing info items" value={summary?.missing_information_items ?? 0} />
            <Stat label="Open questions" value={summary?.open_questions ?? 0} />
            <Stat label="Financial exposures" value={exposures} />
            <Stat label="Iterations" value={`${current.iterations_run}/${current.max_iterations}`} />
          </div>
          <Card
            title={`Findings (${visible.length})`}
            actions={
              <span className="intel-toolbar" style={{ margin: 0 }}>
                <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} aria-label="Filter by category">
                  <option value="all">All categories</option>
                  {[...new Set(findings.map((f) => f.category))].map((c) => <option key={c} value={c}>{label(c)}</option>)}
                </select>
                <label><input type="checkbox" checked={highOnly} onChange={(e) => setHighOnly(e.target.checked)} /> High priority only</label>
              </span>
            }
          >
            {visible.length === 0 ? (
              <EmptyState
                title={current.state === 'COMPLETED' ? 'No findings met the evidence bar' : 'No findings produced'}
                description={current.state === 'COMPLETED' ? 'The investigation finished and found nothing it could support with citations.' : 'See the state notice above and the step log below for why.'}
              />
            ) : (
              visible.map((f) => <FindingCard key={f.id} finding={f} onStatus={(s) => setStatus(f, s)} />)
            )}
          </Card>
          <Card title="Investigation steps">
            <StepTimeline steps={current.steps} />
          </Card>
        </>
      )}
    </div>
  )
}
