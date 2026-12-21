// Mirrors backend/app/schemas/deal_scenario.py - keep in sync with the API.
// Decimal fields are transmitted as strings (Pydantic's Decimal JSON encoding).

export interface MetricResult {
  value: string | null
  reason: string | null
}

export interface DealScenarioInput {
  buyer_company_id: number
  target_company_id: number
  offer_price_per_share: string
  target_shares_outstanding: string
  buyer_shares_outstanding: string
  cash_consideration_percent: string
  stock_consideration_percent: string
  // All fields below have a backend default and may be omitted.
  acquirer_share_price?: string | null
  transaction_fees_percent?: string
  financing_amount?: string
  interest_rate?: string
  tax_rate?: string
  synergy_amount?: string
  synergy_realization_percent?: string
}

export interface DealModelResult {
  equity_purchase_price: string
  target_net_debt: MetricResult
  implied_enterprise_value: MetricResult
  transaction_fees: string
  transaction_value: string
  cash_consideration_amount: string
  stock_consideration_amount: string
  total_consideration: string
  financing_requirement: string
  buyer_available_cash: MetricResult
  additional_financing_needed: MetricResult
}

export interface AccretionDilutionResult {
  buyer_eps: MetricResult
  new_shares_issued: MetricResult
  pro_forma_shares_outstanding: MetricResult
  pro_forma_eps: MetricResult
  eps_accretion_dilution_amount: MetricResult
  eps_accretion_dilution_percent: MetricResult
}

export interface DealScenarioResult {
  inputs: DealScenarioInput
  deal: DealModelResult
  pro_forma: Record<string, unknown>
  accretion_dilution: AccretionDilutionResult
  realized_synergies_after_tax: string
  transaction_value: string
  financing_interest_expense_after_tax: string
  pro_forma_net_income: MetricResult
  pro_forma_eps: MetricResult
  eps_accretion_dilution_percent: MetricResult
}

export interface ScenarioSensitivityRequest {
  base_inputs: DealScenarioInput
  offer_prices: string[]
  synergy_realization_percents: string[]
}

export interface ScenarioSensitivityCell {
  offer_price_per_share: string
  synergy_realization_percent: string
  valid: boolean
  pro_forma_eps: string | null
  eps_accretion_dilution_percent: string | null
  error: string | null
}

export interface ScenarioSensitivityResult {
  cells: ScenarioSensitivityCell[]
}
