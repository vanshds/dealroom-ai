// Mirrors backend/app/schemas/comparable_companies.py, dcf.py, valuation_workbench.py.

import type { CompanyFinancialMetrics, MetricResult } from './financials'

export interface PeerFilters {
  sector?: string | null
  industry?: string | null
  country?: string | null
  is_public?: boolean | null
}

export interface ValuationMultiples {
  pe_ratio: MetricResult
  ev_to_revenue: MetricResult
  ev_to_ebitda: MetricResult
  pb_ratio: MetricResult
}

export interface PeerStatistic {
  metric: string
  sample_size: number
  minimum: string | null
  maximum: string | null
  median: string | null
  mean: string | null
  q1: string | null
  q3: string | null
  reason: string | null
}

export interface TargetPositioning {
  metric: string
  target_value: string | null
  percentile_rank: string | null
  reason: string | null
}

export interface ComparableCompaniesResult {
  target_company_id: number
  filters_applied: PeerFilters
  peer_company_ids: number[]
  peer_count: number
  target_valuation: ValuationMultiples
  peer_statistics: PeerStatistic[]
  positioning: TargetPositioning[]
}

export interface DCFAssumptions {
  projection_years: number
  revenue_growth: string
  operating_margin: string
  tax_rate: string
  da_percent_of_revenue: string
  capex_percent_of_revenue: string
  wc_change_percent_of_revenue: string
  terminal_growth: string
  wacc: string
}

export interface YearProjection {
  year: number
  revenue: string
  ebit: string
  nopat: string
  depreciation_and_amortization: string
  capital_expenditures: string
  change_in_working_capital: string
  unlevered_free_cash_flow: string
  discount_factor: string
  present_value: string
}

export interface HistoricalFcfPoint {
  period: PeriodRefLike
  free_cash_flow: string | null
  reason: string | null
}

interface PeriodRefLike {
  fiscal_year: number
  fiscal_period: string
  period_type: string
  period_end: string
}

export interface DCFResult {
  company_id: number
  valid: boolean
  error: string | null
  base_period: PeriodRefLike | null
  base_revenue: string | null
  historical_fcf: HistoricalFcfPoint[]
  assumptions: DCFAssumptions | null
  projections: YearProjection[]
  terminal_value: string | null
  present_value_of_terminal_value: string | null
  sum_of_present_value_of_fcf: string | null
  enterprise_value: string | null
  net_debt: MetricResult
  equity_value: MetricResult
}

export interface SensitivityCell {
  wacc: string
  terminal_growth: string
  enterprise_value: string | null
  error: string | null
}

export interface SensitivityResult {
  cells: SensitivityCell[]
}

export interface ValuationSummary {
  company_id: number
  methodology_notes: string[]
  unavailable: string[]
  dcf_assumptions: DCFAssumptions
  dcf: DCFResult
  dcf_sensitivity: SensitivityResult | null
  peer_filters: PeerFilters
  comparable_companies: unknown
  financial_metrics: CompanyFinancialMetrics
  dcf_enterprise_value: string | null
  dcf_equity_value: MetricResult
}
