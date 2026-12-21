import type {
  ComparableCompaniesResult,
  DCFAssumptions,
  DCFResult,
  PeerFilters,
  ValuationSummary,
} from '../../types/valuation'
import { postJson } from './client'

export async function getComparableCompanies(
  companyId: number,
  filters?: PeerFilters | null,
): Promise<ComparableCompaniesResult> {
  return postJson(`/api/v1/companies/${companyId}/comps`, filters ?? null)
}

export async function runDcf(companyId: number, assumptions: DCFAssumptions): Promise<DCFResult> {
  return postJson('/api/v1/valuation/dcf', { company_id: companyId, assumptions })
}

export async function runValuationWorkbench(
  companyId: number,
  dcfAssumptions: DCFAssumptions,
  peerFilters?: PeerFilters | null,
  sensitivityWaccValues?: string[],
  sensitivityTerminalGrowthValues?: string[],
): Promise<ValuationSummary> {
  return postJson('/api/v1/valuation/workbench', {
    company_id: companyId,
    dcf_assumptions: dcfAssumptions,
    peer_filters: peerFilters ?? null,
    sensitivity_wacc_values: sensitivityWaccValues ?? null,
    sensitivity_terminal_growth_values: sensitivityTerminalGrowthValues ?? null,
  })
}
