import type { CompanyFinancialMetrics, CompanyFinancialsResponse } from '../../types/financials'
import { getJson } from './client'

export async function getCompanyFinancials(
  companyId: number,
  periodType?: 'annual' | 'quarterly',
): Promise<CompanyFinancialsResponse> {
  const query = periodType ? `?period_type=${periodType}` : ''
  return getJson(`/api/v1/companies/${companyId}/financials${query}`)
}

export async function getCompanyAnalysis(companyId: number): Promise<CompanyFinancialMetrics> {
  return getJson(`/api/v1/companies/${companyId}/analysis`)
}
