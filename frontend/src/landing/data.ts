// ILLUSTRATIVE DATA ONLY.
// Everything in this file is invented sample data used to give the public homepage the look of a
// market terminal. It is NOT live, NOT sourced from any market-data provider and NOT from DealRoom's
// database. The page labels it as such wherever it appears. The only real figures on the homepage are
// the platform-coverage counts fetched from the DealRoom API (see LandingPage).

/** Small deterministic PRNG so sparklines look the same on every load (and never imply live movement). */
export function seededSeries(seed: number, points: number, drift = 0.0006, volatility = 0.012, start = 100): number[] {
  let state = seed >>> 0 || 1
  const next = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0
    return state / 0xffffffff
  }
  const out: number[] = [start]
  for (let i = 1; i < points; i++) {
    const shock = (next() + next() + next() - 1.5) * volatility * 2
    out.push(out[i - 1] * (1 + drift + shock))
  }
  return out
}

export interface IndexQuote {
  name: string
  region: string
  level: number
  change: number
  decimals: number
  seed: number
}

export const INDICES: IndexQuote[] = [
  { name: 'S&P 500', region: 'US', level: 5842.31, change: 0.42, decimals: 2, seed: 11 },
  { name: 'NASDAQ 100', region: 'US', level: 20415.77, change: 0.88, decimals: 2, seed: 23 },
  { name: 'DOW JONES', region: 'US', level: 43120.54, change: -0.11, decimals: 2, seed: 37 },
  { name: 'RUSSELL 2000', region: 'US', level: 2287.9, change: 0.27, decimals: 2, seed: 41 },
  { name: 'STOXX 600', region: 'EU', level: 512.46, change: -0.19, decimals: 2, seed: 53 },
  { name: 'NIKKEI 225', region: 'JP', level: 38842.1, change: 0.63, decimals: 1, seed: 67 },
]

export interface TickerQuote {
  symbol: string
  price: number
  change: number
}

export const TICKER_TAPE: TickerQuote[] = [
  { symbol: 'AAPL', price: 226.41, change: 0.74 },
  { symbol: 'MSFT', price: 431.12, change: 1.12 },
  { symbol: 'NVDA', price: 138.9, change: 2.31 },
  { symbol: 'AMZN', price: 198.65, change: -0.36 },
  { symbol: 'GOOGL', price: 171.28, change: 0.48 },
  { symbol: 'META', price: 589.04, change: 1.67 },
  { symbol: 'JPM', price: 246.8, change: -0.52 },
  { symbol: 'XOM', price: 114.35, change: -1.04 },
  { symbol: 'LLY', price: 812.9, change: 0.91 },
  { symbol: 'ABT', price: 118.22, change: 0.33 },
  { symbol: 'BDX', price: 232.5, change: -0.27 },
  { symbol: 'SYK', price: 371.18, change: 0.58 },
  { symbol: 'MDT', price: 87.64, change: -0.14 },
  { symbol: 'EMR', price: 124.77, change: 0.82 },
  { symbol: 'ITW', price: 262.33, change: 0.21 },
  { symbol: 'GS', price: 603.5, change: 1.38 },
]

export const SECTORS: { name: string; change: number }[] = [
  { name: 'Information Technology', change: 1.42 },
  { name: 'Communication Services', change: 0.96 },
  { name: 'Health Care', change: 0.54 },
  { name: 'Industrials', change: 0.31 },
  { name: 'Financials', change: 0.18 },
  { name: 'Consumer Discretionary', change: -0.07 },
  { name: 'Materials', change: -0.22 },
  { name: 'Utilities', change: -0.41 },
  { name: 'Energy', change: -0.88 },
]

export const MOVERS: { gainers: TickerQuote[]; losers: TickerQuote[] } = {
  gainers: [
    { symbol: 'NVDA', price: 138.9, change: 2.31 },
    { symbol: 'META', price: 589.04, change: 1.67 },
    { symbol: 'GS', price: 603.5, change: 1.38 },
    { symbol: 'MSFT', price: 431.12, change: 1.12 },
  ],
  losers: [
    { symbol: 'XOM', price: 114.35, change: -1.04 },
    { symbol: 'JPM', price: 246.8, change: -0.52 },
    { symbol: 'AMZN', price: 198.65, change: -0.36 },
    { symbol: 'BDX', price: 232.5, change: -0.27 },
  ],
}

export const MULTIPLES: { sector: string; evEbitda: number; pe: number; evRevenue: number }[] = [
  { sector: 'Health Care Equipment', evEbitda: 16.4, pe: 26.9, evRevenue: 4.1 },
  { sector: 'Industrial Machinery', evEbitda: 14.1, pe: 24.2, evRevenue: 2.8 },
  { sector: 'Semiconductors', evEbitda: 21.7, pe: 33.5, evRevenue: 8.9 },
  { sector: 'Banks', evEbitda: 0, pe: 12.4, evRevenue: 0 },
  { sector: 'Software', evEbitda: 24.3, pe: 38.1, evRevenue: 9.6 },
]

export const MNA_ACTIVITY: { quarter: string; value: number }[] = [
  { quarter: "Q1'24", value: 612 },
  { quarter: "Q2'24", value: 701 },
  { quarter: "Q3'24", value: 655 },
  { quarter: "Q4'24", value: 842 },
  { quarter: "Q1'25", value: 790 },
  { quarter: "Q2'25", value: 918 },
]

export const MARKET_CAPS: { symbol: string; cap: string; width: number }[] = [
  { symbol: 'SMPL-A', cap: '$3.41T', width: 100 },
  { symbol: 'SMPL-F', cap: '$3.39T', width: 99 },
  { symbol: 'SMPL-C', cap: '$3.20T', width: 94 },
  { symbol: 'SMPL-G', cap: '$2.09T', width: 61 },
  { symbol: 'SMPL-H', cap: '$2.08T', width: 61 },
]

export const CAPABILITIES = [
  'TARGET SCREENING', 'FINANCIAL ANALYSIS', 'VALUATION', 'COMPS', 'DEAL MODELING', 'SYNERGIES',
  'DUE DILIGENCE', 'DEAL TRUTH', 'MANAGEMENT INTELLIGENCE', 'DEAL STRESS', 'DEAL MEMORY', 'IC MATERIALS',
]

export const ENTRY_STAGES: { title: string; detail: string }[] = [
  { title: 'MARKET INTELLIGENCE', detail: 'Indices · sectors · equities' },
  { title: 'COMPANY INTELLIGENCE', detail: 'Filings · financials · capital structure' },
  { title: 'VALUATION', detail: 'DCF · comparables · multiples' },
  { title: 'DUE DILIGENCE', detail: 'Documents · evidence · deal truth' },
  { title: 'DEALROOM AI', detail: 'Deal workspace online' },
]

// ───────── additional static demo data for the terminal composition (still illustrative) ─────────

export interface ScreenRow {
  symbol: string
  name: string
  price: number
  change: number
  cap: string
  evEbitda: number
}

export const SCREEN_ROWS: ScreenRow[] = [
  { symbol: 'SMPL-A', name: 'Sample Medtech A', price: 118.22, change: 0.33, cap: '$205.1B', evEbitda: 16.4 },
  { symbol: 'SMPL-B', name: 'Sample Industrial B', price: 262.33, change: 0.21, cap: '$74.8B', evEbitda: 14.1 },
  { symbol: 'SMPL-C', name: 'Sample Software C', price: 431.12, change: 1.12, cap: '$3.20T', evEbitda: 24.3 },
  { symbol: 'SMPL-D', name: 'Sample Bank D', price: 246.8, change: -0.52, cap: '$693.0B', evEbitda: 0 },
  { symbol: 'SMPL-E', name: 'Sample Energy E', price: 114.35, change: -1.04, cap: '$482.6B', evEbitda: 7.9 },
  { symbol: 'SMPL-F', name: 'Sample Semis F', price: 138.9, change: 2.31, cap: '$3.39T', evEbitda: 21.7 },
]

export const SNAPSHOT = {
  company: 'SAMPLE COMPANY · FY2025',
  rows: [
    { label: 'REVENUE', value: '$44.33B', delta: 5.7, seed: 7 },
    { label: 'EBITDA', value: '$11.17B', delta: 7.9, seed: 19 },
    { label: 'EPS (DILUTED)', value: '$3.74', delta: 9.1, seed: 31 },
    { label: 'FREE CASH FLOW', value: '$7.40B', delta: -2.4, seed: 43 },
  ],
}

export const DEALS_TAPE: { project: string; sector: string; value: string; status: string }[] = [
  { project: 'PROJECT ATLAS', sector: 'MEDTECH', value: '$4.2B', status: 'ANNOUNCED' },
  { project: 'PROJECT HALCYON', sector: 'INDUSTRIALS', value: '$11.8B', status: 'PENDING' },
  { project: 'PROJECT MERIDIAN', sector: 'SOFTWARE', value: '$2.6B', status: 'CLOSED' },
  { project: 'PROJECT KESTREL', sector: 'ENERGY', value: '$7.1B', status: 'ANNOUNCED' },
]

export type EntryTarget = 'dealroom' | 'portfolio'

export const ENTRY_CONFIG: Record<EntryTarget, { route: string; stages: { title: string; detail: string }[]; kicker: string; finalKicker: string; label: string }> = {
  dealroom: { route: '/deal-room', stages: ENTRY_STAGES, kicker: 'MARKET INTELLIGENCE  →  DEAL INTELLIGENCE', finalKicker: 'DEAL INTELLIGENCE', label: 'Entering DealRoom AI' },
  portfolio: {
    route: '/portfolio',
    stages: [
      { title: 'MARKET DATA', detail: 'Prices · splits · dividends · benchmarks' },
      { title: 'PORTFOLIO', detail: 'Holdings · allocation · history' },
      { title: 'RISK', detail: 'Volatility · drawdown · correlation' },
      { title: 'SCENARIOS', detail: 'Bootstrap · Monte Carlo · ranges' },
      { title: 'PORTFOLIO AI', detail: 'Portfolio workspace online' },
    ],
    kicker: 'MARKET INTELLIGENCE  →  PORTFOLIO INTELLIGENCE', finalKicker: 'PORTFOLIO INTELLIGENCE', label: 'Entering Portfolio AI',
  },
}

export const PORTFOLIO_ITEMS = ['Historical Simulator', 'Risk & Health Score', 'Scenario Ranges', 'News Sentiment', 'AI Chat & Voice']

export const GATEWAY_ITEMS = ['Target Screening', 'Financial Analysis', 'Valuation', 'Due Diligence', 'Deal Modeling', 'Deal Intelligence']
