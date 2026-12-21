export type AIState =
  | 'QUEUED'
  | 'RUNNING'
  | 'COMPLETED'
  | 'PARTIAL'
  | 'NO_EVIDENCE'
  | 'RETRIEVAL_ERROR'
  | 'PROVIDER_ERROR'
  | 'VALIDATION_ERROR'
  | 'FAILED'

export interface IntelligenceFindingRef {
  finding_id: number
  category: string
  title: string
  severity: string
  evidence_strength: string
  origin: string
  citations: Citation[]
  follow_up_questions: string[]
}

// ---- Investigator -------------------------------------------------------------

export interface Citation {
  document_id?: number
  chunk_id?: number
  document_title?: string
  document_type?: string
  page_start?: number
  page_end?: number
  quote?: string
  source?: string
  metric?: string
  value?: string
  period?: string
  scenario_id?: number
  meeting_id?: number
  timestamp?: string
  speaker?: string | null
  extracted_value?: string
}

export interface Finding {
  id: number
  investigation_id: number
  deal_id: number
  category: string
  title: string
  description: string
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info'
  evidence_strength: 'strong' | 'moderate' | 'weak' | 'none'
  financial_exposure: Record<string, string | null> | null
  affected_metric: string | null
  supporting_citations: Citation[]
  contradictory_citations: Citation[]
  missing_information: string[]
  follow_up_questions: string[]
  status: 'open' | 'confirmed' | 'dismissed' | 'unverified'
  origin: string
  created_at: string
}

export interface InvestigationStep {
  id: number
  iteration: number
  phase: string
  category: string | null
  description: string
  state: AIState
  detail: Record<string, unknown>
}

export interface InvestigationSummary {
  findings?: number
  by_severity?: Record<string, number>
  high_priority?: number
  evidence_backed?: number
  contradictions?: number
  missing_information_items?: number
  open_questions?: number
  dropped_without_citation?: number
  documents_in_scope?: number
  llm_calls_used?: number
  iterations_run?: number
}

export interface Investigation {
  id: number
  deal_id: number
  state: AIState
  max_iterations: number
  iterations_run: number
  config: Record<string, unknown>
  summary: InvestigationSummary
  error: string | null
  model_name: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
}

export interface InvestigationDetail extends Investigation {
  steps: InvestigationStep[]
  findings: Finding[]
}

export interface InvestigationConfigInput {
  categories?: string[] | null
  max_iterations: number
  use_llm: boolean
}

export const INVESTIGATION_CATEGORIES = [
  'financial', 'commercial', 'customer', 'supplier', 'operational', 'regulatory', 'legal', 'tax',
  'technology', 'cyber', 'hr', 'management', 'synergy', 'valuation', 'transaction_structure',
] as const

// ---- Deal Truth ----------------------------------------------------------------

export interface ComparisonRow {
  claim_id: number
  source_type: string
  source: string
  value: string
  display: string
  period: string | null
  claim_kind: string
  qualifier: string | null
  quote: string
  citation: Citation | null
}

export interface Contradiction {
  id: number
  metric: string
  period: string | null
  kind: string
  severity: 'high' | 'medium' | 'low'
  claim_ids: number[]
  comparison: ComparisonRow[]
  implication: string | null
  follow_up_question: string | null
  status: string
}

export interface DealTruthDashboard {
  state: AIState
  message: string | null
  total_claims: number
  verified_claims: number
  conflicting_claims: number
  unsupported_claims: number
  stale_claims: number
  high_impact_inconsistencies: number
  claims_by_source: Record<string, number>
  contradictions: Contradiction[]
  last_run_at: string | null
  extraction_notes?: string[]
}

export interface Claim {
  id: number
  source_type: string
  source_id: number | null
  source_label: string
  metric: string
  value: string | null
  unit: string
  period: string | null
  claim_kind: string
  qualifier: string | null
  text: string
  citation: Citation | null
  confidence: number
  status: 'verified' | 'conflicting' | 'unsupported' | 'stale' | 'unchecked'
  in_deal_truth: boolean
}

// ---- Meetings --------------------------------------------------------------------

export interface Meeting {
  id: number
  deal_id: number
  title: string
  source_kind: string
  file_name: string | null
  state: AIState
  error: string | null
  provider: string | null
  summary: MeetingSummary
  speaker_map: Record<string, string>
  duration_seconds: number | null
  included_in_analyst: boolean
  created_at: string
}

export interface QualitativeCheck {
  metric: string
  metric_label: string
  direction: string
  quote: string
  speaker: string
  timestamp: number | null
  verdict: 'requires_verification' | 'consistent_with_history' | 'no_reference'
  historical_trend?: string
  series: { period: string; value: string; display?: string; source: string }[]
  suggested_question?: string
}

export interface ClaimCheck {
  claim_id: number
  metric: string
  metric_label: string
  value: string
  display?: string
  quote: string
  timestamp: string | null
  speaker: string | null
  status: string
  reference_values: { source: string; value: string; display?: string; period: string | null }[]
  document_evidence: { document_id: number; document_title: string; page_start: number; chunk_id: number; quote: string }[]
}

export interface MeetingSummary {
  summary_source?: 'ai' | 'deterministic'
  executive_summary?: string
  key_topics?: string[]
  claim_checks?: ClaimCheck[]
  qualitative_claims?: QualitativeCheck[]
  claims_requiring_verification?: QualitativeCheck[]
  contradictions?: { id: number; metric: string; period: string | null; kind: string; severity: string; comparison: ComparisonRow[]; implication: string | null; follow_up_question: string | null }[]
  new_risks?: { idx: number; speaker: string; timestamp: number | null; quote: string; topic: string | null }[]
  new_information_gaps?: string[]
  follow_up_questions?: string[]
  financial_metrics_mentioned?: { metric: string; label: string; value: string; display?: string; unit: string; period: string | null; quote: string; timestamp: string | null }[]
  deal_assumptions_mentioned?: { metric: string; label: string; value: string; display?: string; unit: string; kind: string; quote: string; timestamp: string | null }[]
  management_commitments?: { question: string; owner: string; timestamp: number | null; source_text: string }[]
  warnings?: string[]
}

export interface MeetingSegment {
  id: number
  idx: number
  speaker: string
  display_speaker: string
  start_seconds: number | null
  end_seconds: number | null
  text: string
  topic: string | null
}

export type OpenRequestStatus = 'OPEN' | 'ANSWERED' | 'PARTIALLY_ANSWERED' | 'DISMISSED'

export interface OpenRequest {
  id: number
  deal_id: number
  meeting_id: number | null
  question: string
  owner: string | null
  source_timestamp: number | null
  source_text: string | null
  category: string | null
  status: OpenRequestStatus
  sent_to_dd: boolean
  is_management_question: boolean
}

export interface MeetingDetail {
  meeting: Meeting
  segments: MeetingSegment[]
  claims: Claim[]
  open_requests: OpenRequest[]
}

export interface MeetingActionResult {
  action: string
  persisted: string
  record_id: number | null
  detail: string | null
}

// ---- Stress -------------------------------------------------------------------------

export interface StressPoint {
  value: string
  outcome: string | null
  reason: string | null
}

export interface FragilityRow {
  variable: string
  label: string
  base_value: string
  classification: 'HIGH SENSITIVITY' | 'MEDIUM SENSITIVITY' | 'LOW SENSITIVITY' | 'UNAVAILABLE'
  reason?: string
  points: StressPoint[]
  tested_range?: [string, string]
  outcome_min?: string
  outcome_max?: string
  swing?: string
  swing_pp?: string
}

export interface Breakpoint {
  variable: string
  label: string
  base_value: string
  search_range: [string, string]
  metric: string
  found: boolean
  value?: string
  reason?: string
  outcome_at_low?: string
  outcome_at_high?: string
}

export interface TwoWayGrid {
  x_variable: string
  y_variable: string
  x_label: string
  y_label: string
  x_values: string[]
  y_values: string[]
  cells: Record<string, string | null>[]
}

export interface DcfCheck {
  valid: boolean
  reason?: string
  equity_purchase_price: string
  dcf_equity_value: string | null
  supports_price?: boolean
  breakpoints?: { field: string; found: boolean; value?: string; meaning?: string; reason?: string; search_range: [string, string] }[]
}

export interface StressResult {
  base?: { outcome: string | null; outcome_pp?: string | null; transaction_value: string; equity_purchase_price?: string; reason?: string }
  fragility_map?: FragilityRow[]
  two_way?: TwoWayGrid | null
  breakpoints?: Breakpoint[]
  dcf?: DcfCheck | null
  engine_runs?: number
  run_budget?: number
  budget_exhausted?: boolean
}

export interface StressInterpretation {
  source?: 'ai' | 'deterministic'
  explanation?: string
  priority_variables?: string[]
  suggested_tests?: { variable: string; label: string; low: string; high: string; rationale: string }[]
  rejected_ai_explanation?: string | null
}

export interface StressRun {
  id: number
  deal_id: number
  scenario_id: number | null
  state: AIState
  config: Record<string, unknown>
  result: StressResult
  interpretation: StressInterpretation
  error: string | null
  created_at: string
}

export interface WhatIfResult {
  overrides: Record<string, string>
  base_outcome: string | null
  outcome: string | null
  delta_percentage_points: string | null
  transaction_value: string | null
  reason: string | null
  saved: boolean
  scenario_id: number | null
}

export interface DcfAssumptionsInput {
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

// ---- Memory ---------------------------------------------------------------------------

export interface MemoryOutcome {
  id: number
  category: string
  metric: string
  projected: string
  actual: string
  variance: string
  variance_percent: string | null
  unit: string
  cause: string | null
  shareable: boolean
}

export interface SimilarDeal {
  deal_id: number
  deal_name: string
  similarity: number
  structured_score: number
  semantic_score: number | null
  matched_on: string[]
  profile: Record<string, string | number | null>
  outcomes: MemoryOutcome[]
}

export interface HistoricalPattern {
  category: string
  unit: string
  current_value: string | null
  historical_min: string | null
  historical_max: string | null
  sample_size: number
  statement: string
  caveat: string
}

export interface SimilarDealsResponse {
  state: AIState
  message: string | null
  current_profile: Record<string, string | number | null>
  similar_deals: SimilarDeal[]
  patterns: HistoricalPattern[]
  lessons: string[]
  semantic_retrieval: string
  deals_in_memory: number
}

export interface MemoryCaptureResult {
  deal_id: number
  entries_written: number
  by_kind: Record<string, number>
  shareable: boolean
  profile: Record<string, string | number | null>
  semantic_indexing: string
}

export interface MemoryEntry {
  id: number
  kind: string
  category: string | null
  title: string
  text: string
  shareable: boolean
}

export interface UserAssumptionInput {
  category: string
  value: string
  unit: string
  basis?: string
}

// ---- Aggregate ---------------------------------------------------------------------------

export interface DealKnowledge {
  investigation: {
    investigation_id: number
    state: AIState
    findings: number
    unresolved: number
    contradictions: number
    missing_information_items: number
    open_questions: number
    error: string | null
    high_priority: { id: number; category: string; title: string; severity: string; evidence_strength: string }[]
  } | null
  deal_truth: {
    state: AIState
    total_claims: number
    verified_claims: number
    conflicting_claims: number
    unsupported_claims: number
    stale_claims: number
    high_impact_inconsistencies: number
    top_contradictions: { id: number; metric: string; period: string | null; severity: string; sources: string[] }[]
  } | null
  management: {
    meetings: number
    latest_meeting: string
    open_requests: number
    claims_requiring_verification: number
    new_risks: number
  } | null
  stress: {
    run_id: number
    state: AIState
    base_eps_accretion_pp: string | null
    top_sensitive: { variable: string; label: string; classification: string; swing_pp: string }[]
    breakpoints: { variable: string; label: string; value: string }[]
  } | null
  memory: {
    captured: boolean
    entries: number
    shared: boolean
    state: AIState
    message: string | null
    similar_deals: { deal_id: number; deal_name: string; similarity: number; matched_on: string[] }[]
    patterns: string[]
    lessons: string[]
  } | null
}
