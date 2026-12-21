import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { errorMessage } from '../lib/api/portfolio'

export interface AsyncState<T> { data: T | null; error: string | null; loading: boolean; reload: () => void }

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps)
  useEffect(() => {
    let live = true
    setLoading(true)
    setError(null)
    run()
      .then((d) => live && setData(d))
      .catch((e) => live && setError(errorMessage(e)))
      .finally(() => live && setLoading(false))
    return () => { live = false }
  }, [run, tick])
  return { data, error, loading, reload: () => setTick((t) => t + 1) }
}

export function Card({ title, children, className = '' }: { title?: string; children: ReactNode; className?: string }) {
  return <section className={`pf-card ${className}`}>{title && <h3>{title}</h3>}{children}</section>
}

export function Kpi({ label, value, sub, tone = '' }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return <div className="pf-kpi"><span>{label}</span><b className={tone}>{value}</b>{sub && <small>{sub}</small>}</div>
}

export function Gaps({ gaps }: { gaps: { area: string; reason: string }[] }) {
  if (!gaps.length) return null
  return (
    <Card title="Data gaps (not estimated)">
      {gaps.map((g, i) => <div key={i} className="pf-gap"><b>{g.area.replace(/_/g, ' ')}</b> — {g.reason}</div>)}
    </Card>
  )
}

export function Loading({ what = 'Loading' }: { what?: string }) {
  return <div className="pf-loading">{what}…</div>
}

export function ErrorBox({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="pf-error">{message} {retry && <button className="pf-btn sm" onClick={retry}>Retry</button>}</div>
}

export function MockTag({ mode }: { mode: string }) {
  return mode === 'mock' ? <span className="pf-tag mock">MOCK PORTFOLIO</span> : null
}

export const DISCLAIMER = 'Portfolio AI provides analytical information only and is not financial, investment, tax or legal advice. Historical results do not predict future returns. Scenario ranges are model-based estimates derived from past data, not forecasts. Market data © Yahoo Finance; news from Google News and Finnhub.'

/** A small "i" in the top-right corner of a card; clicking it opens a plain-language explanation. */
export function InfoButton({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!open) return
    const close = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [open])
  return (
    <>
      <button type="button" className="pf-i" onClick={() => setOpen(true)} aria-label={`Explain: ${title}`} title="What does this mean?">i</button>
      {open && (
        <div className="pf-modal" onClick={() => setOpen(false)}>
          <section className="pf-card pf-info" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
            <button type="button" className="pf-btn sm pf-info-close" onClick={() => setOpen(false)}>Close</button>
            <h2>{title}</h2>
            {children}
          </section>
        </div>
      )}
    </>
  )
}
