import type {
  DealScenarioInput,
  DealScenarioResult,
  ScenarioSensitivityRequest,
  ScenarioSensitivityResult,
} from '../../types/dealScenario'
import type {
  Deal,
  DealArtifact,
  DealArtifactListResponse,
  DealCreateInput,
  DealListResponse,
  DealOverview,
  DealScenarioListResponse,
  DealScenarioRecord,
  DealScopedGenerationRequest,
  DealUpdateInput,
} from '../../types/dealWorkspace'
import type {
  DealAnalystResult,
  DealMemoResult,
  ICMaterialResult,
  ManagementCallResult,
} from '../../types/dealAnalyst'
import type { DueDiligenceAnswer, Risk, GroundingStatus } from '../../types/dueDiligence'
import { getJson, patchJson, postJson } from './client'

export async function createDealScenario(payload: DealScenarioInput): Promise<DealScenarioResult> {
  return postJson('/api/v1/deal-scenario', payload)
}

export async function runScenarioSensitivity(payload: ScenarioSensitivityRequest): Promise<ScenarioSensitivityResult> {
  return postJson('/api/v1/deal-scenario/sensitivity', payload)
}

// ---------------------------------------------------------------------------
// Persistent Deal CRUD (real backend entity - app.models.deal.Deal)
// ---------------------------------------------------------------------------

export async function createDeal(payload: DealCreateInput): Promise<Deal> {
  return postJson('/api/v1/deals', payload)
}

export async function listDeals(page = 1, pageSize = 20): Promise<DealListResponse> {
  return getJson(`/api/v1/deals?page=${page}&page_size=${pageSize}`)
}

export async function getDeal(dealId: number): Promise<Deal> {
  return getJson(`/api/v1/deals/${dealId}`)
}

export async function updateDeal(dealId: number, payload: DealUpdateInput): Promise<Deal> {
  return patchJson(`/api/v1/deals/${dealId}`, payload)
}

// ---------------------------------------------------------------------------
// Deal Overview
// ---------------------------------------------------------------------------

export async function getDealOverview(dealId: number): Promise<DealOverview> {
  return getJson(`/api/v1/deals/${dealId}/overview`)
}

// ---------------------------------------------------------------------------
// Deal Scenarios (persisted M4.4 runs)
// ---------------------------------------------------------------------------

export async function createDealScenarioRecord(
  dealId: number,
  payload: { name: string; inputs: DealScenarioInput }
): Promise<DealScenarioRecord> {
  return postJson(`/api/v1/deals/${dealId}/scenarios`, payload)
}

export async function listDealScenarios(dealId: number): Promise<DealScenarioListResponse> {
  return getJson(`/api/v1/deals/${dealId}/scenarios`)
}

export async function getDealScenario(dealId: number, scenarioId: number): Promise<DealScenarioRecord> {
  return getJson(`/api/v1/deals/${dealId}/scenarios/${scenarioId}`)
}

// ---------------------------------------------------------------------------
// Deal-scoped Due Diligence / Deal Analyst / Memo / Management Call / IC Materials
// (all reuse the unmodified M7/M8 engines, keyed off deal.target_company_id,
// and are saved as DealArtifact rows server-side)
// ---------------------------------------------------------------------------

export async function generateDealRiskExtraction(
  dealId: number,
  payload: DealScopedGenerationRequest = {}
): Promise<{ risks: Risk[]; grounding_status: GroundingStatus; model_name: string | null; error: string | null }> {
  return postJson(`/api/v1/deals/${dealId}/dd/risks`, payload)
}

export async function getSavedDealRiskExtraction(dealId: number): Promise<DealArtifact | null> {
  return getJson(`/api/v1/deals/${dealId}/dd/risks`)
}

export async function askDealDueDiligence(
  dealId: number,
  payload: DealScopedGenerationRequest
): Promise<DueDiligenceAnswer> {
  return postJson(`/api/v1/deals/${dealId}/dd/ask`, payload)
}

export async function generateDealAnalystForDeal(
  dealId: number,
  payload: DealScopedGenerationRequest = {}
): Promise<DealAnalystResult> {
  return postJson(`/api/v1/deals/${dealId}/deal-analyst`, payload)
}

export async function getSavedDealAnalyst(dealId: number): Promise<DealArtifact | null> {
  return getJson(`/api/v1/deals/${dealId}/deal-analyst`)
}

export async function generateDealMemoForDeal(
  dealId: number,
  payload: DealScopedGenerationRequest = {}
): Promise<DealMemoResult> {
  return postJson(`/api/v1/deals/${dealId}/memo`, payload)
}

export async function getSavedDealMemo(dealId: number): Promise<DealArtifact | null> {
  return getJson(`/api/v1/deals/${dealId}/memo`)
}

export async function generateManagementCallForDeal(
  dealId: number,
  payload: DealScopedGenerationRequest = {}
): Promise<ManagementCallResult> {
  return postJson(`/api/v1/deals/${dealId}/management-call`, payload)
}

export async function getSavedManagementCall(dealId: number): Promise<DealArtifact | null> {
  return getJson(`/api/v1/deals/${dealId}/management-call`)
}

export async function generateIcMaterialsForDeal(
  dealId: number,
  payload: DealScopedGenerationRequest = {}
): Promise<ICMaterialResult> {
  return postJson(`/api/v1/deals/${dealId}/ic-materials`, payload)
}

export async function getSavedIcMaterials(dealId: number): Promise<DealArtifact | null> {
  return getJson(`/api/v1/deals/${dealId}/ic-materials`)
}

export async function getDealArtifactHistory(dealId: number, artifactType: string): Promise<DealArtifactListResponse> {
  return getJson(`/api/v1/deals/${dealId}/artifacts/${artifactType}/history`)
}

// ---------------------------------------------------------------------------
// Document <-> Deal linking
// ---------------------------------------------------------------------------

export async function linkDocumentToDeal(documentId: number, dealId: number) {
  return postJson(`/api/v1/documents/${documentId}/link-deal`, { deal_id: dealId })
}

export async function unlinkDocumentFromDeal(documentId: number) {
  return postJson(`/api/v1/documents/${documentId}/unlink-deal`)
}
