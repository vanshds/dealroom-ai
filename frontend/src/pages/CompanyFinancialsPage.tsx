import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/StateViews'
import { getCompany, getCompanyFinancials } from '../lib/api'
import { formatCurrencyCompact } from '../lib/financialFormat'
import type { Company } from '../types/company'
import type { CompanyFinancialsResponse } from '../types/financials'
import './CompanyFinancialsPage.css'

type PeriodFilter = 'all' | 'annual' | 'quarterly'

export function CompanyFinancialsPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  const [company, setCompany] = useState<Company | null>(null)
  const [financials, setFinancials] = useState<CompanyFinancialsResponse | null>(null)
  const [filter, setFilter] = useState<PeriodFilter>('all')
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setState('loading')
    Promise.all([getCompany(id), getCompanyFinancials(id)])
      .then(([c, f]) => {
        if (cancelled) return
        setCompany(c)
        setFinancials(f)
        setState('ready')
      })
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [id])

  if (state === 'loading') return <LoadingState label="Loading financials…" />
  if (state === 'error' || !financials) return <ErrorState description="Could not load financial statements." />

  const periods = financials.periods.filter((p) => filter === 'all' || p.period_type === filter)

  return (
    <div className="financials-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← {company?.legal_name ?? 'Company'}</Link>
        <h1>Financial Statements</h1>
        <p className="page-description">Raw reported figures from the backend's financial tables — nothing here is calculated in the browser.</p>
      </header>

      <div className="period-filter">
        {(['all', 'annual', 'quarterly'] as PeriodFilter[]).map((f) => (
          <button key={f} className={filter === f ? 'filter-active' : ''} onClick={() => setFilter(f)}>
            {f === 'all' ? 'All periods' : f.charAt(0).toUpperCase() + f.slice(1)}
          </button>
        ))}
      </div>

      {periods.length === 0 ? (
        <EmptyState title="No financial periods available" description="This company has no ingested financial data for the selected filter." />
      ) : (
        periods.map((period) => (
          <Card
            key={`${period.fiscal_year}-${period.fiscal_period}-${period.period_type}`}
            title={`FY${period.fiscal_year} ${period.fiscal_period} (${period.period_type}) — ended ${period.period_end}`}
          >
            {period.statements.map((statement) => (
              <div key={statement.statement_type} className="statement-block">
                <div className="statement-header">
                  <h4>{statement.statement_type.replace(/_/g, ' ')}</h4>
                  <span className="statement-provenance">source: {statement.source ?? 'unknown'}{statement.source_reference ? ` (${statement.source_reference})` : ''}</span>
                </div>
                <table className="statement-table">
                  <thead>
                    <tr>
                      <th>Line item</th>
                      <th>Value</th>
                      <th>Scale</th>
                      <th>Type</th>
                    </tr>
                  </thead>
                  <tbody>
                    {statement.line_items.map((item) => (
                      <tr key={item.code}>
                        <td>{item.name}</td>
                        <td>{formatCurrencyCompact(item.value)}</td>
                        <td>{item.scale}</td>
                        <td>{item.value_type}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </Card>
        ))
      )}
    </div>
  )
}
