import { useState } from 'react'
import { getRunLearn, type Learn, type Validation } from '../lib/api/portfolioAlgo'
import { Card, useAsync } from './ui'

const ICON = { good: '✓', warn: '!', info: 'i' } as const

/** Plain-language reading of a finished run. Built by fixed rules from the stored numbers: it teaches, it never advises. */
export function LearnStrip({ runId, kind }: { runId: number; kind: string }) {
  const q = useAsync<Learn>(() => getRunLearn(runId), [runId])
  const [open, setOpen] = useState(true)
  if (q.loading || q.error || !q.data || !q.data.items.length) return null
  return (
    <Card title={`In plain words — what this ${kind === 'portfolio_test' ? 'comparison' : 'result'} means`}>
      <button className="pf-btn sm" style={{ float: 'right' }} onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</button>
      {open && q.data.items.map((it, i) => (
        <div key={i} style={{ display: 'flex', gap: 10, marginBottom: 9 }}>
          <span className={`pf-tag ${it.tone === 'good' ? 'positive' : it.tone === 'warn' ? 'negative' : ''}`} style={{ height: 'fit-content', minWidth: 22, textAlign: 'center' }}>{ICON[it.tone]}</span>
          <div><b>{it.title}</b><div>{it.text}</div></div>
        </div>
      ))}
      {open && <p className="pf-note">{q.data.note}</p>}
    </Card>
  )
}

const BADGE = { validated: ['positive', 'VALIDATED'], needs_work: ['negative', 'RED FLAG'], incomplete: ['', 'NOT VALIDATED'] } as const

export function ValidationBadge({ v }: { v: { status: Validation['status'] } }) {
  const [cls, label] = BADGE[v.status]
  return <span className={`pf-tag ${cls}`}>{label}</span>
}

/** The gate: what has to pass before a strategy can be paper-traded, with a button to the test that is missing. */
export function ValidationPanel({ v, go }: { v: Validation; go: (action: string) => void }) {
  return (
    <Card title="Validation — required before paper trading">
      <p style={{ marginTop: 0 }}><ValidationBadge v={v} /> {v.headline}</p>
      {v.checks.map((c) => (
        <div key={c.key} className="pf-row" style={{ marginBottom: 6, alignItems: 'flex-start', flexWrap: 'nowrap' }}>
          <span className={`pf-tag ${c.state === 'pass' ? 'positive' : c.state === 'fail' ? 'negative' : ''}`} style={{ minWidth: 64, textAlign: 'center' }}>{c.state === 'pass' ? 'PASS' : c.state === 'fail' ? 'FAIL' : 'TO DO'}</span>
          <div style={{ flex: 1 }}><b>{c.label}</b>{!c.required && <span className="pf-dim"> · optional</span>}<div className="pf-dim" style={{ fontSize: 12 }}>{c.detail}</div></div>
          {c.state !== 'pass' && <button className="pf-btn sm" onClick={() => go(c.action)}>{c.state === 'missing' ? 'Run it' : 'Open'}</button>}
        </div>
      ))}
      <p className="pf-note">Passing means no overfitting red flag was found in the history tested. It does not mean the rule will make money. Paper trading uses virtual money only.</p>
    </Card>
  )
}
