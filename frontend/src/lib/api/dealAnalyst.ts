import type {
  DealAnalystRequest,
  DealAnalystResult,
  DealMemoResult,
  ICMaterialResult,
  ManagementCallResult,
} from '../../types/dealAnalyst'
import { postJson } from './client'

export async function generateDealAnalysis(payload: DealAnalystRequest): Promise<DealAnalystResult> {
  return postJson('/api/v1/deal-analyst/analyze', payload)
}

export async function generateDealMemo(payload: DealAnalystRequest): Promise<DealMemoResult> {
  return postJson('/api/v1/deal-analyst/memo', payload)
}

export async function generateManagementCallPrep(payload: DealAnalystRequest): Promise<ManagementCallResult> {
  return postJson('/api/v1/deal-analyst/management-call', payload)
}

export async function generateIcMaterials(payload: DealAnalystRequest): Promise<ICMaterialResult> {
  return postJson('/api/v1/deal-analyst/ic-materials', payload)
}
