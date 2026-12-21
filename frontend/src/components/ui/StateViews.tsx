import './StateViews.css'

export function LoadingState({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="state-view state-loading" role="status">
      <span className="state-spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="state-view state-empty">
      <p className="state-title">{title}</p>
      {description && <p className="state-description">{description}</p>}
    </div>
  )
}

export function ErrorState({ title = 'Something went wrong', description }: { title?: string; description?: string }) {
  return (
    <div className="state-view state-error" role="alert">
      <p className="state-title">{title}</p>
      {description && <p className="state-description">{description}</p>}
    </div>
  )
}

/** For a value the backend explicitly reports as unavailable, with a reason. */
export function Unavailable({ reason }: { reason?: string | null }) {
  return <span className="value-unavailable" title={reason ?? undefined}>Unavailable{reason ? ` — ${reason}` : ''}</span>
}

export function InsufficientEvidence({ label = 'Insufficient evidence' }: { label?: string }) {
  return <span className="value-insufficient-evidence">{label}</span>
}

const GROUNDING_LABELS: Record<string, string> = {
  grounded: 'Grounded',
  partially_grounded: 'Partially grounded',
  insufficient_evidence: 'Insufficient evidence',
  provider_error: 'Provider error',
}

export function GroundingBadge({ status }: { status: string }) {
  return <span className={`grounding-badge grounding-${status}`}>{GROUNDING_LABELS[status] ?? status}</span>
}

export function SuccessToast({ message }: { message: string }) {
  return <div className="success-toast" role="status">{message}</div>
}
