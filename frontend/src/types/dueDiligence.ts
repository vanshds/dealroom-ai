// Mirrors backend/app/schemas/due_diligence.py, dd_analysis.py, risk.py,
// dd_checklist.py, dd_summary.py, dd_followup.py, document_comparison.py.

export type GroundingStatus = 'grounded' | 'partially_grounded' | 'insufficient_evidence' | 'provider_error'

export const DD_CATEGORIES = [
  'business_overview',
  'revenue_drivers',
  'customer_concentration',
  'supplier_concentration',
  'competitive_position',
  'management',
  'litigation',
  'regulatory_risk',
  'operational_risk',
  'financial_risk',
  'debt_and_liquidity',
  'capital_expenditure',
  'related_party_transactions',
  'material_contracts',
  'risks_and_uncertainties',
  'accounting_policies',
  'segment_performance',
  'guidance_and_outlook',
  'acquisition_history',
  'other',
] as const

export type DDCategory = (typeof DD_CATEGORIES)[number]

export interface Citation {
  document_id: number
  document_title: string
  document_type: string
  chunk_id: number
  page_start: number
  page_end: number
  source_reference: string | null
  relevance_score: number
}

export interface RetrievalResult {
  chunk_id: number
  document_id: number
  chunk_index: number
  page_start: number
  page_end: number
  text: string
  similarity_score: number
  document_title: string
  document_type: string
  source_reference: string | null
}

export interface DueDiligenceAnswer {
  company_id: number
  question: string
  answer: string | null
  grounding_status: GroundingStatus
  citations: Citation[]
  evidence: RetrievalResult[]
  model_name: string | null
  error: string | null
}

export interface CategoryAnalysisResult {
  category: DDCategory
  summary: string | null
  key_findings: string[]
  risks: string[]
  evidence: RetrievalResult[]
  citations: Citation[]
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
}

export interface Risk {
  title: string
  category: string
  description: string
  severity: string
  evidence: RetrievalResult[]
  citations: Citation[]
}

export interface RiskExtractionResult {
  risks: Risk[]
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
}

export type ChecklistItemStatus = 'answered' | 'partially_answered' | 'insufficient_evidence' | 'not_reviewed'

export interface DDChecklistItem {
  category: DDCategory
  question: string
  status: ChecklistItemStatus
  evidence_available: boolean
  answer: string | null
  citations: Citation[]
}

export interface DDChecklistResult {
  company_id: number
  items: DDChecklistItem[]
}

export interface FollowUpQuestion {
  question: string
  source_finding: string
  category: string
  citations: Citation[]
}

export interface InformationGap {
  category: string
  question: string
}

export interface DDSummarySection {
  title: string
  summary: string | null
  key_findings: string[]
  citations: Citation[]
  grounding_status: string
}

export interface DDSummaryResult {
  company_id: number
  executive_summary: string
  business: DDSummarySection
  financial: DDSummarySection
  customers: DDSummarySection
  suppliers: DDSummarySection
  operations: DDSummarySection
  management: DDSummarySection
  legal_regulatory: DDSummarySection
  strategic: DDSummarySection
  key_risks: string[]
  information_gaps: InformationGap[]
  follow_up_questions: FollowUpQuestion[]
}

export interface ChangeItem {
  description: string
  citations: Citation[]
}

export interface DocumentComparisonResult {
  company_id: number
  document_id_a: number
  document_id_b: number
  newly_mentioned_topics: ChangeItem[]
  removed_topics: ChangeItem[]
  changed_statements: ChangeItem[]
  changed_risks: ChangeItem[]
  changed_guidance: ChangeItem[]
  changed_strategic_priorities: ChangeItem[]
  grounding_status: GroundingStatus
  model_name: string | null
  error: string | null
}
