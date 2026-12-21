// Mirrors backend/app/schemas/synergy.py - keep in sync with the API.
// Decimal fields are transmitted as strings (Pydantic's Decimal JSON encoding).

export type SynergyCategory = 'revenue' | 'cost' | 'headcount' | 'procurement' | 'other'

export interface SynergyItemInput {
  category: SynergyCategory
  name: string
  annual_run_rate_amount: string
  realization_percent: string
  realization_year: number
  tax_rate: string | null
}

export interface MetricResult {
  value: string | null
  reason: string | null
}

export interface SynergyYearResult {
  year: number
  realized_fraction: string
  annual_gross_synergy: string
  annual_realized_synergy: string
  tax_effected_synergy: MetricResult
  cumulative_tax_effected_synergy: MetricResult
}

export interface SynergyItemResult {
  category: SynergyCategory
  name: string
  annual_run_rate_amount: string
  realization_percent: string
  realization_year: number
  tax_rate: string | null
  years: SynergyYearResult[]
}

export interface SynergySimulationResult {
  projection_years: number
  items: SynergyItemResult[]
  total_run_rate_by_category: Record<string, string>
  total_realized_synergy_by_year: MetricResult[]
  total_tax_effected_synergy_by_year: MetricResult[]
}
