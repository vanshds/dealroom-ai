import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { formatMultiple } from '../lib/financialFormat'
import { MetricTile, MetricGrid, formatPercent, formatCurrency, formatNumber } from '../components/ui/MetricTile'
import { ErrorState, LoadingState } from '../components/ui/StateViews'
import { getCompany, getCompanyAnalysis } from '../lib/api'
import type { Company } from '../types/company'
import type { CompanyFinancialMetrics } from '../types/financials'
import './CompanyAnalysisPage.css'

export function CompanyAnalysisPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  const [company, setCompany] = useState<Company | null>(null)
  const [metrics, setMetrics] = useState<CompanyFinancialMetrics | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setState('loading')
    Promise.all([getCompany(id), getCompanyAnalysis(id)])
      .then(([c, m]) => {
        if (cancelled) return
        setCompany(c)
        setMetrics(m)
        setState('ready')
      })
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [id])

  if (state === 'loading') return <LoadingState label="Computing financial analysis…" />
  if (state === 'error' || !metrics) return <ErrorState description="Could not load financial analysis." />

  return (
    <div className="analysis-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← {company?.legal_name ?? 'Company'}</Link>
        <h1>Financial Analysis</h1>
        <p className="page-description">Computed entirely by the backend's deterministic engine (M3.1) — the browser never calculates a ratio.</p>
      </header>

      {metrics.latest_period && (
        <p className="period-note">
          Latest period: FY{metrics.latest_period.fiscal_year} {metrics.latest_period.fiscal_period} (ended {metrics.latest_period.period_end})
          {metrics.prior_period && ` · Prior: FY${metrics.prior_period.fiscal_year}`}
        </p>
      )}

      <Card title="Growth & Profitability">
        <MetricGrid>
          <MetricTile label="Revenue growth" metric={metrics.revenue_growth} format={formatPercent} />
          <MetricTile label="Gross profit margin" metric={metrics.gross_profit_margin} format={formatPercent} />
          <MetricTile label="Operating margin" metric={metrics.operating_margin} format={formatPercent} />
          <MetricTile label="Net margin" metric={metrics.net_margin} format={formatPercent} />
          <MetricTile label="EBITDA margin" metric={metrics.ebitda_margin} format={formatPercent} />
        </MetricGrid>
      </Card>

      <Card title="Returns & Liquidity">
        <MetricGrid>
          <MetricTile label="ROE" metric={metrics.roe} format={formatPercent} />
          <MetricTile label="ROA" metric={metrics.roa} format={formatPercent} />
          <MetricTile label="Current ratio" metric={metrics.current_ratio} format={formatMultiple} />
          <MetricTile label="Debt to equity" metric={metrics.debt_to_equity} format={formatMultiple} />
          <MetricTile label="Free cash flow" metric={metrics.free_cash_flow} format={formatCurrency} />
        </MetricGrid>
      </Card>

      <Card title="Valuation">
        <MetricGrid>
          {metrics.pe_ratio && <MetricTile label="P/E" metric={metrics.pe_ratio} format={(v) => formatNumber(v, 2)} />}
          {metrics.ev_to_revenue && <MetricTile label="EV / Revenue" metric={metrics.ev_to_revenue} format={(v) => formatNumber(v, 2)} />}
          {metrics.ev_to_ebitda && <MetricTile label="EV / EBITDA" metric={metrics.ev_to_ebitda} format={(v) => formatNumber(v, 2)} />}
          {metrics.price_to_book && <MetricTile label="P/B" metric={metrics.price_to_book} format={(v) => formatNumber(v, 2)} />}
          {metrics.net_debt && <MetricTile label="Net Debt" metric={metrics.net_debt} format={formatCurrency} />}
          {metrics.equity_value && <MetricTile label="Equity Value" metric={metrics.equity_value} format={formatCurrency} />}
        </MetricGrid>
      </Card>
    </div>
  )
}
