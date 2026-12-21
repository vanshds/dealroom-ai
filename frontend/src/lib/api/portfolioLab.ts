import { getJson, postJson } from './client'
import type { PortfolioInput } from './portfolio'

const base = '/api/v1/portfolio'

export type Basis = 'OBSERVED' | 'CALCULATED' | 'ASSUMED' | 'MODELLED' | 'HISTORICAL_ANALOGUE' | 'PROXY' | 'UNAVAILABLE' | 'MIXED'
export interface StressHolding { symbol: string; name?: string; weight: number; impact_pct: number | null; impact_value: number | null; basis: Basis; note: string; beta?: number; r2?: number }
export interface StressAnalogue {
  key: string; name: string; start: string; end: string; description: string | null; source: string; label: string
  reference: { symbol: string; return: number | null; reason: string | null }
  anchor_check: { ok: boolean; message: string | null }
  indices: { symbol: string; label: string; return: number | null; reason: string | null }[]
  sectors: { sector: string; etf: string; return: number | null; reason: string | null }[]
  holdings: { symbol: string; weight: number; return: number | null; basis: Basis; note: string | null }[]
  portfolio: { return: number | null; covered_weight: number; weight_by_basis: Record<string, number> }
  worst_contributors: { symbol: string; contribution: number; return: number; basis: Basis }[]
  best_contributors: { symbol: string; contribution: number; return: number; basis: Basis }[]
}
export interface Distribution { n: number; median?: number; mean?: number; p10?: number; p25?: number; p75?: number; p90?: number; positive_share?: number; worst?: number; best?: number }
export interface FactorFit { available: boolean; beta_per_pp?: number; beta?: number; r2?: number; n?: number; meaningful?: boolean; reliability?: string; scenario_estimate_pct?: number; reason?: string }
export interface StressResult {
  supported: boolean; reason?: string; disclaimer: string; labels: Record<string, string>
  scenario: { text: string; kind: string; kind_label: string; method: string; notes: string[]; parsed: { mechanisms: string[]; shocks: { label: string; magnitude: number | null; unit: string; target_type: string }[]; event_keys: string[] } }
  portfolio: { id: number; name: string; currency: string; as_of: string }
  headline?: { basis: Basis; basis_label: string; statement: string }
  portfolio_impact?: {
    current_value: number; scenario_value: number | null; change_abs: number | null; change_pct: number | null; reason: string | null; currency: string; basis: Basis; dispersion_warning?: string
    range: { low_pct: number; high_pct: number; low_value: number; high_value: number; n: number; statistic: string } | null
    coverage: { weight_covered: number; weight_by_basis: Record<string, number> }
  }
  holding_impacts?: StressHolding[]; analogues?: StressAnalogue[]
  company_events?: { symbol: string; available: boolean; reason?: string; distribution: Distribution; events: { announced: string; timing: string; reaction: number; market_adjusted: number | null; eps_surprise_pct: number | null }[]; conditioning: { available: boolean; reason?: string }; notes: string[] } | null
  sensitivity?: { rates?: FactorFit; oil?: FactorFit } | null
  why?: { mechanisms: string[]; mechanisms_label: string; ai: { state: string; text: string | null; note: string | null } }
  evidence?: string[]; uncertainty?: { observed: string[]; calculated: string[]; assumed: string[]; modelled: string[]; unavailable: string[]; statements: string[] }; data_gaps?: string[]
}
export interface RankRow {
  id: number; name: string; mode: 'real' | 'mock'; rank: number | null; status: string; reason?: string; created: string; historical_start: string; base_currency: string
  baseline_date?: string; as_of?: string; trading_days?: number; calendar_days?: number; value_at_creation?: number; current_value?: number
  since_creation?: number; today?: number | null; today_date?: string | null; annualized?: number | null; volatility?: number | null; sharpe?: number | null; max_drawdown?: number | null
  historical_simulation_return?: number | null; gaps?: Record<string, string>
}
export interface Ranking { sort: string; as_of: string | null; rows: RankRow[]; refresh_problems: string[]; definitions: Record<string, string> }
export interface AlertAction { kind: 'stress' | 'view' | 'alternative'; label: string; query?: string; tab?: string }
export interface PortfolioAlert {
  id: string; portfolio_id: number; portfolio_name: string; key: string; category: string; severity: 'watch' | 'elevated'; title: string; what_changed: string[]
  why_it_matters: string; explore: AlertAction[]; rule: string; headlines?: { headline: string; source: string; url: string }[]
}
export interface PlannerResult {
  generated_at: string; alerts: PortfolioAlert[]; materiality_note: string; disclaimer: string
  portfolios: { id: number; name: string; mode: string; status: string; reason?: string; alerts: number; headline?: string; checks: { key: string; category: string; evaluated: boolean; triggered: boolean; rule: string; reason: string | null }[] }[]
}
export interface AlternativeOption {
  name: string; description: string; annual_return: number; volatility: number; sharpe: number | null; max_drawdown: number; top_weight: number; effective_holdings: number
  weights_percent: Record<string, number>; vs_current: { volatility_change: number; max_drawdown_change: number; top_weight_change: number; return_change: number }; create_payload: PortfolioInput
}
export interface Alternatives {
  available: boolean; reason?: string; disclaimer: string; method_note?: string; lower_concentration?: string
  current?: { annual_return: number; volatility: number; sharpe: number | null; max_drawdown: number; top_weight: number; effective_holdings: number; weights: Record<string, number> }
  options?: AlternativeOption[]; window?: { start: string; end: string; days: number }
}

export const runStress = (id: number, body: { scenario?: string; custom_shocks?: { target: string; pct: number }[]; spillover?: boolean; use_llm?: boolean }) =>
  postJson<StressResult>(`${base}/portfolios/${id}/stress`, body)
export const getStressExamples = () => getJson<{ examples: string[] }>(`${base}/stress/examples`)
export const getRanking = (sort: string, refresh = true) => getJson<Ranking>(`${base}/ranking?sort=${sort}&refresh=${refresh}`)
export const getPlanner = () => getJson<PlannerResult>(`${base}/planner`)
export const getAlternatives = (id: number) => getJson<Alternatives>(`${base}/portfolios/${id}/alternatives`)
