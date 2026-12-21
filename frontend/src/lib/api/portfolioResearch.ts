import { getJson, postJson } from './client'

const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const base = '/api/v1/portfolio'

export type Basis = 'OBSERVED' | 'DERIVED' | 'UNAVAILABLE' | 'MODELLED'
export interface RMetric { value: number | null; basis: Basis; reason?: string | null; formula?: string | null; unit?: string | null; note?: string | null; inputs?: Record<string, unknown> | null }
export interface RRow { key: string; label: string; unit: 'currency' | 'pct' | 'per_share'; values: (number | null)[]; basis: Basis[] }
export interface PeerRow { symbol: string; name?: string | null; market_cap?: number | null; pe?: number | null; ev_ebitda?: number | null; ev_revenue?: number | null; operating_margin?: number | null; gross_margin?: number | null; net_margin?: number | null; roe?: number | null; roic?: number | null; revenue_growth?: number | null; debt_to_equity?: number | null; size_vs_target?: number | null }
export interface RangeEntry { available: boolean; reason?: string; start?: string; price_return?: number; total_return?: number; benchmark_return?: number | null }
export interface ResearchRisk { category: string; risk: string; evidence: string; transmission: string; source: string; kind: string }
export interface Catalyst { title: string; evidence: string; source: string; basis: string; guaranteed: boolean }
export interface ScenarioYear { year: number; revenue: number; operating_margin: number; operating_income: number; fcf_margin: number | null; free_cash_flow: number | null }
export interface Dossier {
  symbol: string; generated_at: string; version: string; disclosure: string
  header: { company: string; ticker: string; exchange: string | null; currency: string; sector: string | null; industry: string | null; country: string | null; website: string | null; price: RMetric; price_date: string; market_cap: RMetric; enterprise_value: RMetric; high_52w: RMetric; low_52w: RMetric; beta: RMetric; data_as_of: { price: string; financials: string | null; generated: string } }
  business: { overview: string | null; available: boolean; source?: string | null; filed?: string | null; reason?: string | null }
  industry: { sector: string | null; industry: string | null; peers: string[]; note: string }
  financials: { periods: string[]; rows: RRow[]; sources: string[]; years: number }
  quality: Record<string, RMetric | string>
  valuation: Record<string, unknown> & { pe: RMetric; pe_ttm_provider: RMetric; forward_pe_provider: RMetric; pb: RMetric; ev_revenue: RMetric; ev_ebitda: RMetric; ev_fcf: RMetric; fcf_yield: RMetric; peg: RMetric; dividend_yield_provider: RMetric; no_target_price: string; as_of_note: string
    history: Record<string, { label: string; points: { period: string; value: number }[]; current: number | null; context: { percentile: number; min: number; median: number; max: number; n: number } | null }>
    peer_statistics: Record<string, { label: string; n: number; median: number; p25: number; p75: number }> }
  peers: { available: boolean; reason?: string | null; peers: PeerRow[]; selection?: string }
  price: { last_price: number; as_of: string; benchmark: string; ranges: Record<string, RangeEntry>; volatility_1y: { value: number | null }; max_drawdown: { value: number | null; peak_date?: string | null; trough_date?: string | null }; series: { dates: string[]; price: number[]; total_return_index: number[]; benchmark_index: (number | null)[] | null } }
  risks: ResearchRisk[]
  catalysts: { near_term: Catalyst[]; medium_term: Catalyst[]; long_term: Catalyst[]; long_term_note: string; disclaimer: string }
  news: { items: { headline: string; source: string; url: string; published_at: string; sentiment: string }[]; errors: { reason: string }[] }
  earnings: { available: boolean; reason?: string; distribution: { n: number; median?: number; p25?: number; p75?: number; positive_share?: number; worst?: number; best?: number }; events: { announced: string; timing: string; reaction: number; market_adjusted: number | null; eps_surprise_pct: number | null }[]; next?: { date: string; hour?: string; epsEstimate?: number; revenueEstimate?: number } | null; conditioning: { available: boolean; reason?: string } }
  scenarios: { available: boolean; reason?: string; method?: string; label?: string; base_revenue?: number; horizon_years?: number; scenarios?: Record<string, { assumptions: { revenue_growth: number; operating_margin: number; fcf_margin: number | null }; years: ScenarioYear[] }> }
  sources: { name: string; used_for: string; retrieved: string; url?: string; reference?: string }[]
  data_gaps: string[]
}
export interface ResearchSections {
  key_facts: { text: string; ref: string }[]; key_debates: { question: string; evidence: string; gap: string }[]; key_risks: { category: string; risk: string; evidence: string; source: string; kind: string }[]
  key_catalysts: { title: string; evidence: string; basis: string }[]; valuation_context: string[]; what_would_change_the_view: string[]; note: string
}
export interface ResearchAi { summary: { sections: ResearchSections; ai: { state: string; text: string | null; note: string | null } } }
export interface ResearchChanged {
  what_changed: { deterministic: string[]; headlines: { headline: string; source: string; published_at: string; url: string; sentiment: string }[]; ai: { state: string; text: string | null; note: string | null } }
}
export interface ResearchAnswer { state: string; answer: string; intent?: string; note?: string; method: string; sections: { key_numbers: { label: string; value: string }[]; why: string[]; limitations: string[]; sources: string[] } }

export const getResearch = (symbol: string, refresh = false) => getJson<Dossier>(`${base}/research/${encodeURIComponent(symbol)}?refresh=${refresh}`)
export const getResearchAi = (symbol: string) => getJson<ResearchAi>(`${base}/research/${encodeURIComponent(symbol)}/ai?with_changed=false`)
export const getResearchChanged = (symbol: string) => getJson<ResearchChanged>(`${base}/research/${encodeURIComponent(symbol)}/changed`)
export const askResearch = (symbol: string, question: string) => postJson<ResearchAnswer>(`${base}/research/${encodeURIComponent(symbol)}/chat`, { question })
export const researchPdfUrl = (symbol: string, includeAi = true) => `${API_BASE_URL}${base}/research/${encodeURIComponent(symbol)}/report.pdf?include_ai=${includeAi}&download=true`

export interface DocEvidence { point: string; quote: string }
export interface DocQA { analyst_question: string; management_response: string; assessment: 'direct' | 'partial' | 'evasive' | 'unclear'; quote: string }
export interface DocAnalysis {
  document_type: string; company_and_period: string; executive_summary: string[]
  reported_results: DocEvidence[]; guidance_and_outlook: DocEvidence[]; growth_drivers: DocEvidence[]; margins_and_costs: DocEvidence[]; cash_flow_and_capital_allocation: DocEvidence[]
  management_tone: string; confidence_signals: DocEvidence[]; hedging_signals: DocEvidence[]; qa_highlights: DocQA[]; risks_and_red_flags: DocEvidence[]
  supports_the_thesis: DocEvidence[]; challenges_the_thesis: DocEvidence[]; questions_for_management: string[]; items_to_monitor: string[]; not_covered: string[]
}
export interface DocumentResult {
  state: 'COMPLETED' | 'NO_PROVIDER' | 'PROVIDER_ERROR'; filename: string; kind: string; characters: number; words: number; truncated: boolean; disclosure: string
  analysis: DocAnalysis | null; quote_check?: { checked: number; verified: number; removed: number }; warnings: string[]; note?: string; model?: string | null
}

/** Upload a transcript / filing / audio file for CFA-style analysis. Audio can take a few minutes to transcribe. */
export async function analyzeResearchDocument(symbol: string, file: File, company: string, focus: string): Promise<DocumentResult> {
  const form = new FormData()
  form.append('file', file)
  form.append('company', company)
  form.append('focus', focus)
  const res = await fetch(`${API_BASE_URL}${base}/research/${encodeURIComponent(symbol)}/document`, { method: 'POST', body: form, credentials: 'include' })
  if (!res.ok) {
    let msg = `Upload failed (${res.status})`
    try { const b = await res.json(); const d = b?.detail ?? b?.error?.message; if (typeof d === 'string') msg = d } catch { /* keep default */ }
    throw new Error(msg)
  }
  return res.json()
}
