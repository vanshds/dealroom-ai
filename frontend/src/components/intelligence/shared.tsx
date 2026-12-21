import { Link } from 'react-router-dom'
import type { AIState, Citation } from '../../types/dealIntelligence'
import { summarizeProviderError } from '../ui/ProviderErrorBanner'
import './intelligence.css'

const STATE_LABELS: Record<AIState, string> = {
  QUEUED: 'Queued',
  RUNNING: 'Running',
  COMPLETED: 'Completed',
  PARTIAL: 'Partial',
  NO_EVIDENCE: 'No evidence',
  RETRIEVAL_ERROR: 'Retrieval error',
  PROVIDER_ERROR: 'AI provider error',
  VALIDATION_ERROR: 'Validation error',
  FAILED: 'Failed',
}

const STATE_EXPLANATIONS: Partial<Record<AIState, string>> = {
  PARTIAL: 'Some steps completed; others failed. Results below are real but incomplete.',
  NO_EVIDENCE: 'Nothing was found to analyse. This is different from "no issues found".',
  RETRIEVAL_ERROR: 'Document search failed. This is different from "no findings".',
  PROVIDER_ERROR: 'The AI provider failed (often a quota or availability issue). This is different from "no findings".',
  VALIDATION_ERROR: 'The input could not be processed.',
  FAILED: 'The run failed unexpectedly.',
}

export function AIStateBadge({ state }: { state: AIState }) {
  return <span className={`intel-state intel-state-${state.toLowerCase()}`}>{STATE_LABELS[state] ?? state}</span>
}

/** Shows the right message for a non-success state; renders nothing for COMPLETED. */
export function AIStateNotice({ state, error, message }: { state: AIState; error?: string | null; message?: string | null }) {
  if (state === 'COMPLETED') return null
  const detail = error ? summarizeProviderError(error) ?? error : null
  return (
    <div className={`intel-notice intel-notice-${state.toLowerCase()}`} role={state === 'RUNNING' || state === 'QUEUED' ? 'status' : 'alert'}>
      <AIStateBadge state={state} />
      <span>{message ?? STATE_EXPLANATIONS[state] ?? ''}{detail ? ` (${detail})` : ''}</span>
    </div>
  )
}

export function SeverityBadge({ severity }: { severity: string }) {
  return <span className={`intel-badge intel-severity-${severity}`}>{severity}</span>
}

export function StrengthBadge({ strength }: { strength: string }) {
  return <span className={`intel-badge intel-strength-${strength}`}>{strength} evidence</span>
}

export function formatSeconds(seconds: number | null | undefined): string {
  if (seconds == null) return 'n/a'
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`
}

export function pct(value: string | number | null | undefined, digits = 1): string {
  if (value == null || value === '') return '—'
  const n = Number(value)
  return Number.isFinite(n) ? `${(n * 100).toFixed(digits)}%` : '—'
}

export function formatClaimValue(value: string | null, unit: string): string {
  if (value == null) return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return value
  if (unit === 'ratio') return `${(n * 100).toFixed(1)}%`
  const abs = Math.abs(n)
  if (abs >= 1e9) return `$${(n / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `$${(n / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `$${(n / 1e3).toFixed(1)}K`
  return `$${n.toFixed(2)}`
}

export function label(text: string): string {
  return text.replace(/_/g, ' ')
}

/** One piece of evidence: a document passage (links to the viewer, highlighting the chunk), a meeting moment, or a data point. */
export function CitationItem({ citation }: { citation: Citation }) {
  if (citation.document_id) {
    return (
      <li className="intel-citation">
        <div className="intel-citation-head">
          <Link to={`/documents/${citation.document_id}${citation.chunk_id ? `?chunk=${citation.chunk_id}` : ''}`}>
            {citation.document_title ?? `Document ${citation.document_id}`}
          </Link>
          {citation.page_start != null && <span className="intel-muted"> · p.{citation.page_start}{citation.page_end && citation.page_end !== citation.page_start ? `–${citation.page_end}` : ''}</span>}
        </div>
        {citation.quote && <blockquote>{citation.quote}</blockquote>}
      </li>
    )
  }
  if (citation.meeting_id) {
    return (
      <li className="intel-citation">
        <div className="intel-citation-head">Management meeting · {citation.timestamp ?? 'n/a'}{citation.speaker ? ` · ${citation.speaker}` : ''}</div>
        {citation.quote && <blockquote>{citation.quote}</blockquote>}
      </li>
    )
  }
  return (
    <li className="intel-citation">
      <div className="intel-citation-head">
        {citation.source === 'scenario' ? 'Deal scenario' : 'Database'} · {label(citation.metric ?? 'data point')}
        {citation.period ? ` · ${citation.period}` : ''}{citation.value != null ? ` = ${citation.value}` : ''}
      </div>
    </li>
  )
}

export function CitationBlock({ title, citations }: { title: string; citations: Citation[] }) {
  if (citations.length === 0) return null
  return (
    <details className="intel-details">
      <summary>{title} ({citations.length})</summary>
      <ul className="intel-citation-list">{citations.map((c, i) => <CitationItem key={i} citation={c} />)}</ul>
    </details>
  )
}

export function Stat({ label: text, value, tone }: { label: string; value: string | number; tone?: 'danger' | 'warn' | 'good' }) {
  return (
    <div className={`intel-stat ${tone ? `intel-stat-${tone}` : ''}`}>
      <div className="intel-stat-value">{value}</div>
      <div className="intel-stat-label">{text}</div>
    </div>
  )
}
