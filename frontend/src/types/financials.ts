// Mirrors backend/app/schemas/financial_statements.py and financial_analysis.py.

export interface FinancialLineItemValue {
  code: string
  name: string
  value: string
  unit: string
  scale: string
  value_type: string
  currency: string | null
  source: string | null
  source_reference: string | null
}

export interface FinancialStatementRead {
  statement_type: string
  source: string | null
  source_reference: string | null
  line_items: FinancialLineItemValue[]
}

export interface FinancialPeriodRead {
  fiscal_year: number
  fiscal_period: string
  period_type: string
  period_start: string
  period_end: string
  statements: FinancialStatementRead[]
}

export interface CompanyFinancialsResponse {
  company_id: number
  periods: FinancialPeriodRead[]
}

export interface MetricResult {
  value: string | null
  reason: string | null
  as_of_date: string | null
  source: string | null
}

export interface PeriodRef {
  fiscal_year: number
  fiscal_period: string
  period_type: string
  period_end: string
}

export interface CompanyFinancialMetrics {
  company_id: number
  latest_period: PeriodRef | null
  prior_period: PeriodRef | null
  revenue_growth: MetricResult
  gross_profit_margin: MetricResult
  operating_margin: MetricResult
  net_margin: MetricResult
  ebitda_margin: MetricResult
  roe: MetricResult
  roa: MetricResult
  current_ratio: MetricResult
  debt_to_equity: MetricResult
  free_cash_flow: MetricResult
  ebitda: MetricResult | null

  pe_ratio: MetricResult | null
  ev_to_revenue: MetricResult | null
  ev_to_ebitda: MetricResult | null
  price_to_book: MetricResult | null
  net_debt: MetricResult | null
  equity_value: MetricResult | null
}
