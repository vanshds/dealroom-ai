// Mirrors backend/app/schemas/market_data.py.

import { getJson, postJson } from './client'

export interface Security {
  id: number
  company_id: number
  security_id: string
  ticker: string | null
  exchange: string | null
  cik: string | null
  provider_symbol: string | null
  isin: string | null
  cusip: string | null
  start_date: string | null
  end_date: string | null
  active_flag: boolean
  mapping_confidence: string | null
  mapping_source: string | null
  created_at: string
  updated_at: string
}

export interface MarketPrice {
  id: number
  company_id: number
  security_id: number
  provider_name: string
  provider_symbol: string
  exchange: string | null
  price_date: string
  open_price: string | null
  high_price: string | null
  low_price: string | null
  close_price: string | null
  adjusted_close: string | null
  volume: number | null
  currency: string | null
  source_reference: string | null
  quality_status: string | null
  retrieval_timestamp: string
}

export interface SharesOutstandingHistory {
  id: number
  company_id: number
  security_id: number
  as_of_date: string
  shares_basic: string | null
  shares_diluted: string | null
  share_class: string | null
  source_provider: string
  effective_date: string | null
  quality_status: string | null
  retrieval_timestamp: string
}

export interface CorporateAction {
  id: number
  security_id: number
  action_type: string
  effective_date: string | null
  ex_date: string
  record_date: string | null
  ratio: string | null
  description: string | null
  adjustment_factor: string | null
  source_provider: string
  retrieval_timestamp: string
}

export interface MarketSnapshot {
  id: number
  company_id: number
  security_id: number
  as_of_date: string
  share_price: string | null
  shares_outstanding: string | null
  diluted_shares: string | null
  market_cap: string | null
  debt_total: string | null
  cash_total: string | null
  net_debt: string | null
  enterprise_value: string | null
  source_provider: string
  quality_status: string | null
  retrieval_timestamp: string
}

export interface MarketDataIngestResult {
  company_id: number
  [key: string]: unknown
}

export async function getMarketSnapshot(companyId: number): Promise<MarketSnapshot | null> {
  return getJson(`/api/v1/companies/${companyId}/market-snapshot`)
}

export interface MarketSnapshotBackfillResult {
  status: string
  snapshot_id?: number
  share_price?: string
  shares_outstanding?: string
  market_cap?: string
  as_of_date?: string
}

/** On-demand quote from Finnhub for one company FMP hasn't covered - never bulk, never FMP. */
export async function backfillMarketSnapshot(companyId: number): Promise<MarketSnapshotBackfillResult> {
  return postJson(`/api/v1/companies/${companyId}/market-snapshot/backfill`)
}

export async function getSecurities(companyId: number): Promise<Security[]> {
  return getJson(`/api/v1/companies/${companyId}/securities`)
}

export async function getMarketPrices(companyId: number): Promise<MarketPrice[]> {
  return getJson(`/api/v1/companies/${companyId}/market-prices`)
}

export async function getSharesHistory(companyId: number): Promise<SharesOutstandingHistory[]> {
  return getJson(`/api/v1/companies/${companyId}/shares-history`)
}

export async function getCorporateActions(companyId: number): Promise<CorporateAction[]> {
  return getJson(`/api/v1/companies/${companyId}/corporate-actions`)
}
