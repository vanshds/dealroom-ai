import { getJson, postJson } from './client'

const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const base = '/api/v1/portfolio/algo'

export interface Operand { factor?: string | null; params?: Record<string, unknown>; value?: number | null }
export interface Rule { left: Operand; op: string; right: Operand }
export interface Spec {
  name: string; thesis: string; universe: { kind: string; symbols: string[]; limit?: number | null; membership?: Record<string, (string | null)[][]> | null }
  filters: Rule[]; filter_logic: 'AND' | 'OR'; rank: { factor: string; params: Record<string, unknown>; direction: 'asc' | 'desc' } | null; top_n: number | null
  weighting: string; rebalance: string; custom_days?: number | null
  costs: { commission_bps: number; spread_bps: number; slippage_bps: number; exchange_fee_bps: number; tax_bps: number }
  benchmark: string | null; parameters: Record<string, number>; param_grid: Record<string, number[]>
}
export interface RuleRow { rule: string; text: string }
export interface Parsed { spec: Spec; stated: { field: string; value: string; from: string }[]; defaults: { field: string; value: string; reason: string }[]; unsupported: string[]; method: string; rules: RuleRow[]; spec_error: string | null }
export interface Factors { factors: Record<string, { label: string; group: string; params: Record<string, number> }>; operators: string[]; weightings: string[]; rebalance: string[]; universes: string[]; execution: string }
export interface Num { value: number | null; reason?: string | null }
export interface Metrics {
  initial_capital: number; final_value: number; total_return: number; cagr: Num; volatility: Num; sharpe: Num; sortino: Num; max_drawdown: Num & { peak_date?: string; trough_date?: string }; calmar: Num
  turnover_annualized: number | null; rebalances: number; total_costs: number; costs_pct_of_capital: number; avg_holdings: number | null; benchmark_return: number | null
  beta?: Num; tracking_error?: Num; information_ratio?: Num
}
export interface BacktestResult {
  capital: number; effective_start: string; end: string; metrics: Metrics; total_costs: number; survivorship_bias: boolean
  cost_attribution?: { gross_return: number; costs_drag: number; net_return: number; total_costs: number; traded_value: number; gross_final_value: number; net_final_value: number; note: string }
  series: { dates: string[]; equity: number[]; drawdown: number[]; benchmark: number[] | null; rolling_sharpe: (number | null)[]; rolling_volatility: (number | null)[] }
  rebalances: { decision_date: string; execution_date: string; weights: Record<string, number>; holdings: number; turnover: number; cost: number; notes: string[] }[]
  sector_exposure: { date: string; exposure: Record<string, number> }[]; annual_returns: Record<string, number>; contribution: Record<string, number>
  methodology: { execution: string; survivorship: string | null; costs: string }; data_notes: string[]; data: { symbols_used: number; symbols_skipped: Record<string, string> }
}
export interface WalkForward { rows: { train: string[]; test: string[]; chosen_params?: Record<string, number>; in_sample?: Record<string, number | null>; out_of_sample?: Record<string, number | null> | null; skipped?: string | null }[]; summary: { windows: number; windows_evaluated: number; flag: string | null; sharpe_retention: number | null; cagr: { in_sample: number | null; out_of_sample: number | null; degradation: number | null }; sharpe: { in_sample: number | null; out_of_sample: number | null; degradation: number | null }; volatility: { in_sample: number | null; out_of_sample: number | null }; max_drawdown: { in_sample: number | null; out_of_sample: number | null } }; selection: string }
export interface Robustness { available: boolean; reason?: string; metric: string; x_param: string; y_param: string | null; x_values: number[]; y_values: number[]; grid: (number | null)[][]; stable_region?: boolean[][]; best_cell?: { x: number; y: number | null; value: number }; recommended_cell?: { x: number; y: number | null; why: string }; fragile_peak?: boolean; overfitting_flags?: string[]; positive_share?: number }
export interface MonteCarlo { label: string; method: string; caveat: string; paths: number; final_value: Record<string, number>; cagr: Record<string, number>; max_drawdown: Record<string, number>; probability_of_loss: number; probability_drawdown_over_20: number; histogram: { counts: number[]; edges: number[] } }
export interface Regimes { rows: { regime: string; days: number; available: boolean; reason?: string; strategy?: { annualized_return: number; volatility: number; sharpe: number | null; hit_rate: number }; benchmark?: { annualized_return: number }; relative_annualized?: number }[]; notes: string[]; weakest_regime_vs_benchmark: string | null; definitions: string }
export interface OptimResult { method: string; label: string; weights: Record<string, number>; optimized: { expected_return: number; volatility: number; sharpe: number | null; sortino: number | null; max_drawdown: number; risk_contribution: Record<string, number> }; current: { expected_return: number; volatility: number; sharpe: number | null; max_drawdown: number } | null; turnover_vs_current: number | null; label_note: string; views_note?: string; prior_note?: string }
export interface Run { id: number; kind: string; status: 'queued' | 'running' | 'completed' | 'failed'; progress: number; error: string | null; created_at: string; params: Record<string, unknown>; headline?: { total_return: number; cagr: number | null; sharpe: number | null; max_drawdown: number | null; final_value: number; run_id: number }; result?: Record<string, unknown> | null }
export interface ValidationCheck { key: string; label: string; state: 'pass' | 'fail' | 'missing'; required: boolean; detail: string; action: string }
export interface Validation { status: 'validated' | 'needs_work' | 'incomplete'; validated: boolean; headline: string; checks: ValidationCheck[]; version: number }
export interface Version { id: number; version: number; note: string | null; created_at: string; spec: Spec; rules: RuleRow[]; runs: Run[]; validation: Validation }
export interface StrategyView { id: number; name: string; thesis: string; latest_version: number; versions: Version[]; paper: PaperSummary[] }
export interface StrategyRow { id: number; name: string; thesis: string; latest_version: number; versions: number; universe: string; rebalance: string; backtest: { total_return: number; cagr: number | null; sharpe: number | null; max_drawdown: number | null; run_id: number } | null; validation: { status: Validation['status']; validated: boolean } }
export interface PaperSummary { id: number; strategy_id: number; capital: number; start_date: string; status: string; label: string }
export interface PaperState extends PaperSummary { state: 'ACTIVE' | 'PENDING'; strategy: string; version: number; disclaimer: string; current_value: number; daily_pnl: number; daily_pnl_pct?: number; total_pnl: number; total_return?: number; positions: { symbol: string; target_weight: number; quantity: number; last_price: number; market_value: number; unrealised_pnl: number }[]; target_weights: Record<string, number> | null; rebalances: BacktestResult['rebalances']; turnover_annualized?: number; max_drawdown?: number; as_of: string; message?: string; pending_note?: string; validation: { walk_forward_done: boolean; overfitting_flag: string | null }; series?: BacktestResult['series'] | null; notes: string[] }
export interface Compare { window: string[]; dates: string[]; equity: Record<string, number[]>; drawdown: Record<string, number[]>; rolling_sharpe: Record<string, (number | null)[]>; annual_returns: Record<string, Record<string, number>>; table: { label: string; run_id: number | null; cagr: number | null; volatility: number | null; sharpe: number | null; max_drawdown: number | null; total_return: number; turnover: number | null; costs_pct: number | null }[]; notes: string[]; note: string }
export interface AnalystReply { state: string; answer: string; sections: { key_numbers: { label: string; value: string }[]; why: string[]; limitations: string[]; sources: string[] }; examples: string[]; ai?: { state: string; text: string | null }; note?: string }

export const getFactors = () => getJson<Factors>(`${base}/factors`)
export const parseStrategy = (text: string) => postJson<Parsed>(`${base}/parse`, { text, use_llm: true })
export const listStrategies = () => getJson<{ strategies: StrategyRow[] }>(`${base}/strategies`)
export const getStrategy = (id: number) => getJson<StrategyView>(`${base}/strategies/${id}`)
export const createStrategy = (spec: Spec, name?: string, thesis?: string) => postJson<StrategyView>(`${base}/strategies`, { spec, name, thesis })
export const newVersion = (id: number, spec: Spec, note?: string) => postJson<StrategyView>(`${base}/strategies/${id}/versions`, { spec, note })
export const startRun = (id: number, kind: string, params: Record<string, unknown>, version?: number) => postJson<Run>(`${base}/strategies/${id}/runs`, { kind, params, version, sync: false })
export const getRun = (id: number) => getJson<Run>(`${base}/runs/${id}`)
export const compareRuns = (run_ids: number[]) => postJson<Compare>(`${base}/compare`, { run_ids, include_buy_hold: true })
export const createPaper = (id: number, capital: number, version?: number) => postJson<PaperSummary>(`${base}/strategies/${id}/paper`, { capital, version })
export const getPaper = (id: number) => getJson<PaperState>(`${base}/paper/${id}`)
export const askAnalyst = (id: number, question: string, version?: number) => postJson<AnalystReply>(`${base}/strategies/${id}/chat`, { question, version })
export const strategyReportUrl = (id: number, version?: number) => `${API_BASE_URL}${base}/strategies/${id}/report.pdf?include_ai=false&download=true${version ? `&version=${version}` : ''}`
export const optimizePortfolio = (id: number, methods: string[]) => postJson<{ results: OptimResult[]; label_note: string }>(`/api/v1/portfolio/portfolios/${id}/optimize`, { methods })

export interface LibraryEntry { key: string; name: string; family: string; difficulty: string; needs_fundamentals: boolean; summary: string; explain: string; exploits: string; fails: string; look_for: string[]; rules: string[]; rebalance: string }
export interface Library { strategies: LibraryEntry[]; universes: { key: string; label: string }[]; note: string }
export interface LearnItem { title: string; text: string; tone: 'good' | 'warn' | 'info' }
export interface Learn { run_id: number; kind: string; items: LearnItem[]; note: string }
export interface TodayRow { symbol: string; current_weight: number; rule_weight: number; action: 'hold' | 'increase' | 'reduce' | 'exit' | 'add' }
export interface PortfolioTest {
  window: string[]; capital: number; symbols: string[]; notes: string[]; survivorship_bias?: boolean
  series: { dates: string[]; rule: number[]; hold: number[]; benchmark?: number[] }
  table: { label: string; total_return: number; cagr: number | null; volatility: number | null; sharpe: number | null; max_drawdown: number | null; final_value: number }[]
  verdict: { beat_hold: boolean; excess_total_return: number; cost_drag: number; headline: string; lines: string[] }
  today: { as_of: string; rows: TodayRow[]; rule_cash: number; notes: string[]; disclaimer: string }
  portfolio: { id: number; name: string; holdings: number }
}

export const getLibrary = () => getJson<Library>(`${base}/library`)
export const createFromLibrary = (key: string, body: { universe: string; portfolio_id?: number | null; limit?: number }) => postJson<StrategyView>(`${base}/library/${key}/create`, { auto_validate: true, ...body })
export const getRunLearn = (runId: number) => getJson<Learn>(`${base}/runs/${runId}/learn`)
