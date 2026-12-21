import { getJson, postJson, request } from './client'

const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const base = '/api/v1/portfolio'

export interface Metric { value: number | null; reason?: string | null; note?: string | null }
export interface HoldingInput { symbol: string; mode: 'amount' | 'percent' | 'quantity'; value: number; purchase_price?: number | null; purchase_date?: string | null }
export interface PortfolioInput {
  name: string; market: 'US' | 'IN' | 'MIXED'; base_currency: string; start_date: string; initial_value: number
  mode: 'real' | 'mock'; notes?: string | null; holdings: HoldingInput[]
}
export interface PortfolioSummary {
  id: number; name: string; market: string; base_currency: string; mode: 'real' | 'mock'; start_date: string; initial_value: number
  label: string | null; notes: string | null; benchmark_symbol: string | null; warnings?: { message?: string }[]
  holdings: { symbol: string; name: string; mode: string; value: number; purchase_price: number | null; purchase_date: string | null }[]
}
export interface ListRow {
  id: number; name: string; market: string; base_currency: string; mode: 'real' | 'mock'; start_date: string; initial_value: number; holdings: number
  symbols: string[]; status: 'ok' | 'unavailable'; reason?: string; current_value?: number; total_return?: number | null; as_of?: string
  daily_change?: { amount: number; pct: number } | null; overall_score?: number | null; profile?: string | null
}
export interface HoldingRow {
  symbol: string; name: string; sector: string | null; market: string; currency: string; execution_date: string; initial_amount: number; net_invested: number
  current_value: number; gain: number; return_pct: number; price_return_pct: number; contribution_pct: number; weight_initial: number; weight_current: number
  purchase_price_split_adjusted: number; purchase_price_as_traded: number; shares_split_adjusted: number; shares_as_traded: number; current_price: number
  splits_since: { date: string; ratio: number }[]; dividends_since_total_local: number; stale: boolean
}
export interface Dimension { score: number | null; weight: number; inputs: Record<string, unknown>; formula: string; reason?: string }
export interface Series {
  dates: string[]; resolution: string; portfolio: number[]; price_basis: number[]; benchmark: number[] | null; drawdown: number[]
  holdings: Record<string, number[]>; rolling_volatility: { dates: string[]; values: (number | null)[] }
}
export interface Analysis {
  portfolio: { id: number; name: string; base_currency: string; mode: 'real' | 'mock'; start_date: string; label: string | null; benchmark_symbol: string }
  as_of: string; execution_start: string
  summary: {
    invested: number; current_value: number; absolute_gain: number; total_return: Metric; price_only_return: number | null; annualized_return: Metric
    days_held: number; daily_change: { amount: number; pct: number; date: string } | null
  }
  holdings: HoldingRow[]
  metrics: {
    returns: { daily: Record<string, Metric & { date?: string }>; monthly: { month: string; return: number }[]; monthly_stats: { best: number | null; worst: number | null } }
    risk: {
      volatility: Metric; sharpe: Metric; sortino: Metric; downside_deviation: Metric; beta: Metric; alpha_annual: Metric
      max_drawdown: Metric & { peak_date: string | null; trough_date: string | null; recovery_date: string | null }
      var: { var_pct: Metric; cvar_pct: Metric; var_amount: Metric; confidence: number }
    }
    benchmark: { label: string; price_label?: string; available: boolean; price_return?: number; total_return?: number; portfolio_price_return?: number | null; excess_price_return?: number | null; excess_total_return?: number | null; reason?: string; currency_note?: string; correlation?: Metric; tracking_error?: Metric }
  }
  construction: {
    holdings_count: number
    concentration: { top_holding: string | null; top_holding_pct: Metric; hhi: Metric; effective_holdings: Metric }
    sector_exposure: { name: string; weight: number }[]; geographic_exposure: { name: string; weight: number }[]; currency_exposure: { name: string; weight: number }[]
    correlation: { symbols: string[]; matrix: (number | null)[][] } | null; average_correlation: Metric
    liquidity: { positions: { symbol: string; days_to_liquidate: number }[]; missing: string[] }
  }
  scorecard: { dimensions: Record<string, Dimension>; overall_score: number | null; stars: number | null; excluded: Record<string, string>; profile: string; weights_note: string }
  drawdown_episodes: { peak_date: string; trough_date: string; recovery_date: string | null; depth: number }[]
  advanced?: {
    risk_contribution: { available: boolean; reason?: string; portfolio_volatility?: number; diversification_ratio?: number; note?: string; observations?: number
      holdings?: { symbol: string; weight: number; standalone_volatility: number; marginal_contribution: number; contribution_to_volatility: number; pct_of_risk: number }[] }
    systematic_vs_idiosyncratic: { available: boolean; reason?: string; beta?: number; r_squared?: number; systematic_share?: number; idiosyncratic_share?: number; systematic_volatility?: number; idiosyncratic_volatility?: number; total_volatility?: number; note?: string }
    active: { available: boolean; reason?: string; active_return_annual?: number; tracking_error?: number; information_ratio?: number | null; note?: string }
  }
  series: Series | null; data_gaps: { area: string; reason: string }[]; warnings: { message?: string }[] | string[]; methodology: string[]
  tracking: {
    created_at: string | null; days_since_creation: number | null; value_at_creation: number; current_value: number; change_since_creation: number
    change_since_creation_pct: number | null; daily_change: { amount: number; pct: number } | null
    since_last_visit: { previous_viewed_at: string; previous_value: number; change: number; change_pct: number | null } | null
  }
  events: { date: string; kind: string; title: string }[]
}
export interface ScenarioBand { low: number; high: number; label: string }
export interface ScenarioMethod {
  available?: boolean; reason?: string; percentiles?: Record<string, number>; bands?: { bear: ScenarioBand; base: ScenarioBand; bull: ScenarioBand }
  return_bands?: { bear: ScenarioBand; base: ScenarioBand; bull: ScenarioBand }; probability_of_loss?: number; median_return?: number
}
export interface ScenarioHorizon { label: string; trading_days: number; methods: Record<string, ScenarioMethod>; notes: string[] }
export interface Scenarios {
  disclaimer: string; drift: string; paths: number; history_days: number; available: boolean; reason?: string
  horizons?: Record<string, ScenarioHorizon>; methods?: unknown; portfolio: { current_value: number; base_currency: string; as_of: string }
}
export interface TimelineItem { date: string; kind: string; title: string; phase: 'simulation' | 'tracking' | 'news'; detail: Record<string, unknown> }
export interface TimelineResult { dates: { created: string; simulation_start: string; requested_start: string; tracking_start: string; as_of: string }; mode: 'real' | 'mock'; items: TimelineItem[] }
export interface NewsItem { headline: string; source: string; url: string; published_at: string; sentiment: 'positive' | 'neutral' | 'negative'; score: number; method: string; symbol?: string }
export interface NewsResult {
  portfolio_sentiment: string | null; portfolio_score: number | null; coverage: string; explanation: string | null; disclaimer: string; lookback_days: number
  holdings: { symbol: string; name: string; weight: number | null; contribution: number | null; count: number; counts: Record<string, number>; mean_score: number | null; sentiment: string | null; items: NewsItem[]; reason: string | null }[]
  latest: NewsItem[]; fetch_errors: { symbol: string; provider: string; reason: string }[]
}
export interface Compare {
  portfolios: { id: number; name: string; base_currency: string; mode: string; start_date: string }[]; same_start_date: string | null
  table: { label: string; key: string; format: 'money' | 'pct' | 'num' | 'text'; values: (number | string | null)[]; leader_index: number | null }[]
  common_window: { start: string; end: string }
  growth_of_100: { dates: string[]; series: Record<string, number[]>; benchmark: { label: string; values: number[] } | null }
  drawdown: { dates: string[]; series: Record<string, number[]> }; rolling_volatility: Record<string, { dates: string[]; values: (number | null)[] }>
  risk_return: { id: number; name: string; volatility: number | null; return: number | null; return_basis: string }[]
  allocations: Record<string, { symbol: string; name: string; weight: number }[]>; sector_exposure: Record<string, { name: string; weight: number }[]>
  contributions: Record<string, { symbol: string; contribution: number | null }[]>; portfolio_correlation: { names: string[]; matrix: (number | null)[][] } | null; notes: string[]
}
export interface Dashboard {
  portfolios: { id: number; name: string; status: string; reason?: string; base_currency: string; mode: string; current_value?: number; total_return?: number | null; overall_score?: number | null; profile?: string }[]
  market_exposure: Record<string, { name: string; value: number; weight: number }[]>
  top_performers: { portfolio: string; portfolio_id: number; symbol: string; name: string; return_pct: number }[]
  bottom_performers: { portfolio: string; portfolio_id: number; symbol: string; name: string; return_pct: number }[]
  top_risks: { portfolio: string; portfolio_id: number; dimension: string; score: number }[]
  insights: string[]; insights_note: string; news: { symbol: string; headline: string; source: string; url: string; published_at: string; sentiment: string }[]
}
export interface ChatSections { key_numbers: { label: string; value: string }[]; why: string[]; limitations: string[]; sources: string[] }
export interface ChatReply { state: string; answer: string; sections?: ChatSections; method?: string; note?: string; facts_used: string[]; disclaimer?: string; transcript?: string; examples: string[] }
export interface SecurityHit { symbol: string; name: string; exchange: string | null; currency: string; market: string; sector: string | null }

export const searchSecurities = (q: string, market?: string) =>
  getJson<{ results: SecurityHit[] }>(`${base}/search?q=${encodeURIComponent(q)}${market && market !== 'MIXED' ? `&market=${market}` : ''}`)
export const getDashboard = () => getJson<Dashboard>(`${base}/dashboard`)
export const listPortfolios = () => getJson<{ portfolios: ListRow[] }>(`${base}/portfolios`)
export const getPortfolio = (id: number) => getJson<PortfolioSummary>(`${base}/portfolios/${id}`)
export const createPortfolio = (body: PortfolioInput) => postJson<PortfolioSummary>(`${base}/portfolios`, body)
export const updatePortfolio = (id: number, body: Partial<PortfolioInput>) =>
  request<PortfolioSummary>(`${base}/portfolios/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const deletePortfolio = (id: number) => request<void>(`${base}/portfolios/${id}`, { method: 'DELETE' })
export const duplicatePortfolio = (id: number, name?: string, mode?: 'real' | 'mock') => postJson<PortfolioSummary>(`${base}/portfolios/${id}/duplicate`, { name, mode })
export const rebalancePortfolio = (id: number, body: { mode: 'equal' | 'weights'; date?: string; weights?: Record<string, number> }) => postJson<{ date: string }>(`${base}/portfolios/${id}/rebalance`, body)
export const getAnalysis = (id: number, riskFree = 0) => postJson<Analysis>(`${base}/portfolios/${id}/analysis`, { risk_free_rate: riskFree })
export const getScenarios = (id: number) => postJson<Scenarios>(`${base}/portfolios/${id}/scenarios`, {})
export const getTimeline = (id: number) => getJson<TimelineResult>(`${base}/portfolios/${id}/timeline`)
export const getNews = (id: number, refresh = true) => getJson<NewsResult>(`${base}/portfolios/${id}/news?refresh=${refresh}`)
export const comparePortfolios = (ids: number[], sameStart?: string) => postJson<Compare>(`${base}/compare`, { portfolio_ids: ids, same_start_date: sameStart || null })
export const askPortfolio = (question: string, ids: number[]) => postJson<ChatReply>(`${base}/chat`, { question, portfolio_ids: ids })
export async function askVoice(blob: Blob, ids: number[]): Promise<ChatReply> {
  const form = new FormData()
  form.append('audio', blob, 'voice.webm')
  const res = await fetch(`${API_BASE_URL}${base}/chat/voice?portfolio_ids=${ids.join(',')}`, { method: 'POST', body: form, credentials: 'include' })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : body?.detail?.message ?? `Voice request failed (${res.status})`)
  return body as ChatReply
}

/** Human-readable message from an ApiError detail. */
export function errorMessage(err: unknown): string {
  const detail = (err as { detail?: unknown })?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message)
  if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg ?? '').filter(Boolean).join('; ')
  return err instanceof Error ? err.message : 'Request failed'
}
