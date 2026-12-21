// Mirrors backend/app/schemas/deal_analyst.py, deal_memo.py, management_call.py, ic_material.py.

import type { Company } from './company'
import type { DealScenarioInput, DealScenarioResult } from './dealScenario'
import type { CompanyFinancialMetrics } from './financials'
import type { IntelligenceFindingRef } from './dealIntelligence'
import type { Citation, DDSummaryResult, DueDiligenceAnswer, FollowUpQuestion, GroundingStatus, InformationGap, Risk } from './dueDiligence'
import type { ComparableCompaniesResult, DCFAssumptions, DCFResult, PeerFilters } from './valuation'
import type { SynergyItemInput, SynergySimulationResult } from './synergy'

export interface DealAnalystRequest {
  company_id: number
  peer_filters?: PeerFilters | null
  dcf_assumptions?: DCFAssumptions | null
  transaction_scenario?: DealScenarioInput | null
  synergy_items?: SynergyItemInput[] | null
  synergy_projection_years?: number
  dd_question?: string | null
  document_type?: string | null
  document_id?: number | null
  top_k?: number
}

export interface DealIntelligence {
  company_id: number
  company: Company
  financial_metrics: CompanyFinancialMetrics
  comparable_companies: ComparableCompaniesResult | null
  dcf: DCFResult | null
  deal_scenario: DealScenarioResult | null
  synergies: SynergySimulationResult | null
  total_documents: number
  processed_documents: number
  dd_summary: DDSummaryResult
  dd_answer: DueDiligenceAnswer | null
  risk_extraction: { risks: Risk[]; grounding_status: GroundingStatus }
  methodology_notes: string[]
}

export interface ReasoningStep {
  step: string
  conclusion: string
  based_on_facts: string[]
  citations: Citation[]
}

export interface DealAnalystResult {
  company_id: number
  key_observations: string
  financial_observations: string
  valuation_observations: string
  transaction_observations: string
  synergy_observations: string
  dd_observations: string
  risks: Risk[]
  information_gaps: InformationGap[]
  follow_up_questions: FollowUpQuestion[]
  citations: Citation[]
  evidence: unknown[]
  intelligence: DealIntelligence
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
  reasoning_chain?: ReasoningStep[]
  intelligence_findings?: IntelligenceFindingRef[]
}

export interface DealMemoResult {
  company_id: number
  transaction_overview: string
  target_overview: string
  financial_profile: string
  valuation: string
  transaction_structure: string
  synergies: string
  accretion_dilution: string
  dd_findings: string
  key_risks: Risk[]
  information_gaps: InformationGap[]
  key_questions: FollowUpQuestion[]
  citations: Citation[]
  methodology_assumptions: string[]
  intelligence: DealIntelligence
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
  intelligence_findings?: IntelligenceFindingRef[]
}

export type ManagementQuestionCategory = 'financial' | 'commercial' | 'operational' | 'legal' | 'strategic' | 'transaction'
export type QuestionPriority = 'high' | 'medium' | 'low'

export interface ManagementQuestion {
  question: string
  rationale: string
  category: ManagementQuestionCategory
  priority: QuestionPriority
  evidence: Citation[]
}

export interface ManagementCallResult {
  company_id: number
  questions: ManagementQuestion[]
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
}

export interface ICMaterialResult {
  company_id: number
  transaction_summary: string
  strategic_rationale: string
  financial_profile: string
  valuation: string
  transaction_economics: string
  synergy_case: string
  accretion_dilution: string
  dd_findings: string
  key_risks: Risk[]
  information_gaps: InformationGap[]
  diligence_questions: FollowUpQuestion[]
  assumptions: string[]
  citations: Citation[]
  intelligence: DealIntelligence
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
  intelligence_findings?: IntelligenceFindingRef[]
}
