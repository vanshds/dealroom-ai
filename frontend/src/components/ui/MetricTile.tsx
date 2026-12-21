import type { ReactNode } from 'react'
import './MetricTile.css'
import { Unavailable } from './StateViews'
import { formatCurrencyCompact, formatMultiple, formatPercent as formatPercentCentral } from '../../lib/financialFormat'

interface MetricResultLike {
  value: string | null
  reason: string | null
  as_of_date?: string | null
  source?: string | null
}

export function MetricTile({ label, metric, format }: { label: string; metric: MetricResultLike; format?: (v: string) => string }) {
  return (
    <div className="metric-tile">
      <span className="metric-tile-label">{label}</span>
      {metric.value === null ? (
        <Unavailable reason={metric.reason} />
      ) : (
        <>
          <span className="metric-tile-value">{format ? format(metric.value) : metric.value}</span>
          {(metric.as_of_date || metric.source) && (
            <span className="metric-tile-metadata">
              {metric.source && <span className="metric-source">{metric.source}</span>}
              {metric.source && metric.as_of_date && <span> · </span>}
              {metric.as_of_date && <span className="metric-date">As of {metric.as_of_date}</span>}
            </span>
          )}
        </>
      )}
    </div>
  )
}

export function MetricGrid({ children }: { children: ReactNode }) {
  return <div className="metric-grid">{children}</div>
}

// Re-exported from the centralized formatter (lib/financialFormat.ts) so
// existing call sites keep working - new code should import directly from
// there instead of through this component module.
export const formatPercent = formatPercentCentral
export const formatCurrency = formatCurrencyCompact
export const formatNumber = formatMultiple
