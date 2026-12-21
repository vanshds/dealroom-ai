// Mirrors backend/app/schemas/deal.py, deal_scenario_record.py, deal_artifact.py,
// deal_overview.py, deal_generation.py.

import type { Company } from './company'
import type { DealScenarioInput, DealScenarioResult } from './dealScenario'
import type { MetricResult } from './financials'

export type DealType = 'buy_side' | 'sell_side' | 'merger_of_equals' | 'other'
export type DealStatus = 'draft' | 'active' | 'closed' | 'archived'

export interface Deal {
  id: number
  name: string
  deal_type: DealType
  buyer_company_id: number
  target_company_id: number
  status: DealStatus
  description: string | null
  created_at: string
  updated_at: string
}

export interface DealCreateInput {
  name: string
  deal_type?: DealType
  buyer_company_id: number
  target_company_id: number
  status?: DealStatus
  description?: string | null
}

export type DealUpdateInput = Partial<DealCreateInput>

export interface DealListResponse {
  items: Deal[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface ResolvedFieldInfo {
  value: string
  source: string | null
  as_of_date: string | null
}

export interface DealScenarioRecord {
  id: number
  deal_id: number
  name: string
  inputs: DealScenarioInput
  results: DealScenarioResult
  /** Fields auto-filled from existing market data rather than typed by the
   * user (e.g. acquirer_share_price from the buyer's latest market
   * snapshot) - empty if every input was user-provided. */
  resolved_fields: Record<string, ResolvedFieldInfo>
  created_at: string
  updated_at: string
}

export interface DealScenarioListResponse {
  items: DealScenarioRecord[]
  total: number
}

export type ArtifactType = 'risk_extraction' | 'dd_summary' | 'deal_analyst' | 'deal_memo' | 'management_call' | 'ic_materials'

export interface DealArtifact<T = unknown> {
  id: number
  deal_id: number
  artifact_type: ArtifactType
  content: T
  model_name: string | null
  grounding_status: string | null
  created_at: string
}

export interface DealArtifactListResponse {
  items: DealArtifact[]
  total: number
}

export interface ArtifactStatus {
  generated: boolean
  created_at: string | null
  grounding_status: string | null
}

import type { DealKnowledge } from './dealIntelligence'

export interface DealOverview {
  intelligence?: DealKnowledge | null
  id: number
  name: string
  deal_type: DealType
  status: DealStatus
  description: string | null
  buyer_company: Company
  target_company: Company
  active_scenario_name: string | null
  offer_price_per_share: MetricResult | null
  transaction_value: MetricResult | null
  pro_forma_eps: MetricResult | null
  eps_accretion_dilution_percent: MetricResult | null
  realized_synergies_after_tax: MetricResult | null
  target_enterprise_value: MetricResult | null
  target_market_cap: MetricResult | null
  document_count: number
  dd_risk_count: number | null
  dd_risk_extraction: ArtifactStatus
  deal_analyst: ArtifactStatus
  deal_memo: ArtifactStatus
  management_call: ArtifactStatus
  ic_materials: ArtifactStatus
}

export interface DealScopedGenerationRequest {
  peer_filters?: unknown
  dcf_assumptions?: unknown
  transaction_scenario?: DealScenarioInput | null
  synergy_items?: unknown
  synergy_projection_years?: number
  dd_question?: string | null
  document_type?: string | null
  document_id?: number | null
  top_k?: number
}
