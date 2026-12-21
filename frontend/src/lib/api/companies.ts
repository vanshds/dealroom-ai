import type {
  Company,
  CompanyFilters,
  CompanyListResponse,
  ScreeningRequest,
  ScreeningResponse,
} from '../../types/company'
import { getJson, postJson } from './client'

export async function getHealth(): Promise<{ status: string }> {
  return getJson('/api/v1/health')
}

export interface GetCompaniesParams extends CompanyFilters {
  page?: number
  page_size?: number
}

export interface CompanyUniverseStats {
  total_companies: number
  companies_with_financial_data: number
  companies_with_market_data: number
  dcf_ready_companies: number
  comps_ready_companies: number
  full_valuation_ready_companies: number
  companies_with_valuation_ready_data: number
}

export async function getUniverseStats(): Promise<CompanyUniverseStats> {
  return getJson('/api/v1/companies/universe-stats')
}

export async function getCompanies(params: GetCompaniesParams = {}): Promise<CompanyListResponse> {
  const query = new URLSearchParams()

  if (params.page) query.set('page', String(params.page))
  if (params.page_size) query.set('page_size', String(params.page_size))
  if (params.q) query.set('q', params.q)
  if (params.legal_name) query.set('legal_name', params.legal_name)
  if (params.ticker) query.set('ticker', params.ticker)
  if (params.country) query.set('country', params.country)
  if (params.sector) query.set('sector', params.sector)
  if (params.industry) query.set('industry', params.industry)
  if (params.is_public !== undefined) query.set('is_public', String(params.is_public))

  const queryString = query.toString()
  return getJson<CompanyListResponse>(`/api/v1/companies${queryString ? `?${queryString}` : ''}`)
}

export async function getCompany(id: number): Promise<Company> {
  return getJson<Company>(`/api/v1/companies/${id}`)
}

export async function screenCompanies(payload: ScreeningRequest): Promise<ScreeningResponse> {
  return postJson<ScreeningResponse>('/api/v1/companies/screen', payload)
}
