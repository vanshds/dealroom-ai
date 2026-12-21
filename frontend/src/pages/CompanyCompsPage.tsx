import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { EmptyState, ErrorState, LoadingState, Unavailable } from '../components/ui/StateViews'
import { getCompany, getComparableCompanies } from '../lib/api'
import { formatMultiple } from '../lib/financialFormat'
import { BarSeriesChart } from '../components/ui/charts/BarSeriesChart'
import type { Company } from '../types/company'
import type { ComparableCompaniesResult, PeerStatistic, TargetPositioning } from '../types/valuation'
import './CompanyCompsPage.css'

const MULTIPLES = [
  { key: 'pe_ratio', label: 'P/E' },
  { key: 'ev_to_revenue', label: 'EV / Revenue' },
  { key: 'ev_to_ebitda', label: 'EV / EBITDA' },
  { key: 'pb_ratio', label: 'P/B' },
] as const

/** A compact Q1–median–Q3 range bar with the target plotted on it - not
 * decorative: it's the fastest way to see whether the target is cheap,
 * rich, or in line with peers, which the table alone doesn't show. */
function ordinal(value: string | number): string {
  const n = Math.round(Number(value))
  const mod100 = n % 100
  const suffixes: Record<number, string> = { 1: 'st', 2: 'nd', 3: 'rd' }
  return `${n}${mod100 >= 11 && mod100 <= 13 ? 'th' : (suffixes[n % 10] ?? 'th')}`
}

function RangeBar({ q1, median, q3, target }: { q1: number; median: number; q3: number; target: number | null }) {
  const lo = Math.min(q1, target ?? q1)
  const hi = Math.max(q3, target ?? q3)
  const span = hi - lo || 1
  const pct = (v: number) => ((v - lo) / span) * 100

  return (
    <div className="comps-range-bar" title={`Q1 ${formatMultiple(q1)} · Median ${formatMultiple(median)} · Q3 ${formatMultiple(q3)}`}>
      <div className="comps-range-track">
        <div className="comps-range-iqr" style={{ left: `${pct(q1)}%`, width: `${pct(q3) - pct(q1)}%` }} />
        <div className="comps-range-median" style={{ left: `${pct(median)}%` }} />
        {target !== null && <div className="comps-range-target" style={{ left: `${pct(target)}%` }} />}
      </div>
      <div className="comps-range-labels">
        <span>{formatMultiple(q1)}</span>
        <span>{formatMultiple(median)}</span>
        <span>{formatMultiple(q3)}</span>
      </div>
    </div>
  )
}

function MultipleRow({
  label,
  targetValue,
  targetReason,
  stat,
  positioning,
  peerCount,
}: {
  label: string
  targetValue: string | null
  targetReason: string | null
  stat: PeerStatistic | undefined
  positioning: TargetPositioning | undefined
  peerCount: number
}) {
  const sampleSize = stat?.sample_size ?? 0
  const hasRange = stat?.q1 != null && stat?.q3 != null && stat?.median != null

  return (
    <tr>
      <td>{label}</td>
      <td>{targetValue === null ? <Unavailable reason={targetReason} /> : formatMultiple(targetValue)}</td>
      <td>{stat?.median == null ? <Unavailable reason={stat?.reason} /> : formatMultiple(stat.median)}</td>
      <td>
        {hasRange ? (
          <RangeBar
            q1={Number(stat!.q1)}
            median={Number(stat!.median)}
            q3={Number(stat!.q3)}
            target={targetValue !== null ? Number(targetValue) : null}
          />
        ) : (
          <Unavailable reason={stat?.reason} />
        )}
      </td>
      <td>
        {positioning?.percentile_rank == null ? (
          <Unavailable reason={positioning?.reason} />
        ) : (
          ordinal(positioning.percentile_rank)
        )}
      </td>
      <td className="comps-sample-size">
        {sampleSize} of {peerCount} peers
      </td>
    </tr>
  )
}

export function CompanyCompsPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  const [company, setCompany] = useState<Company | null>(null)
  const [result, setResult] = useState<ComparableCompaniesResult | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setState('loading')
    Promise.all([getCompany(id), getComparableCompanies(id)])
      .then(([c, r]) => {
        if (cancelled) return
        setCompany(c)
        setResult(r)
        setState('ready')
      })
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [id])

  if (state === 'loading') return <LoadingState label="Selecting peers…" />
  if (state === 'error' || !result) return <ErrorState description="Could not load comparable companies." />

  return (
    <div className="comps-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← {company?.legal_name ?? 'Company'}</Link>
        <h1>Comparable Companies</h1>
        <p className="page-description">
          {result.peer_count} peer{result.peer_count === 1 ? '' : 's'} selected by sector/industry/country filters (M3.2).
        </p>
      </header>

      {result.peer_count === 0 ? (
        <EmptyState title="No peers found" description="No companies in the universe matched this target's default peer filters." />
      ) : (
        <>
          <TargetVsPeerChart result={result} />
          <Card title="Valuation multiples">
          <table className="comps-table">
            <thead>
              <tr>
                <th>Multiple</th>
                <th>Target</th>
                <th>Peer median</th>
                <th>Peer range (Q1–Q3)</th>
                <th>Target percentile</th>
                <th>Valid sample</th>
              </tr>
            </thead>
            <tbody>
              {MULTIPLES.map(({ key, label }) => (
                <MultipleRow
                  key={key}
                  label={label}
                  targetValue={result.target_valuation[key].value}
                  targetReason={result.target_valuation[key].reason}
                  stat={result.peer_statistics.find((s) => s.metric === key)}
                  positioning={result.positioning.find((p) => p.metric === key)}
                  peerCount={result.peer_count}
                />
              ))}
            </tbody>
          </table>
          <p className="comps-note">
            Each multiple is calculated only from peers with sufficient underlying data ("valid sample") - a peer
            missing an input is excluded from that multiple's statistics, never treated as zero, and never causes the
            whole multiple to show Unavailable.
          </p>
        </Card>
        </>
      )}
    </div>
  )
}

function TargetVsPeerChart({ result }: { result: ComparableCompaniesResult }) {
  const groups = MULTIPLES.map(({ key, label }) => {
    const targetValue = result.target_valuation[key].value
    const median = result.peer_statistics.find((s) => s.metric === key)?.median
    const bars: { name: string; value: number; className?: string }[] = []
    if (targetValue !== null) bars.push({ name: 'Target', value: Number(targetValue) })
    if (median != null) bars.push({ name: 'Peer median', value: Number(median), className: 'chart-bar-secondary' })
    return { label, bars }
  }).filter((g) => g.bars.length > 0)

  if (groups.length === 0) return null

  return (
    <Card title="Target vs Peer Median">
      <BarSeriesChart groups={groups} />
    </Card>
  )
}
