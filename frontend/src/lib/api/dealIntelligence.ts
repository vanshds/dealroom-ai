import type {
  Claim,
  DcfAssumptionsInput,
  DealKnowledge,
  DealTruthDashboard,
  Finding,
  Investigation,
  InvestigationConfigInput,
  InvestigationDetail,
  Meeting,
  MeetingActionResult,
  MeetingDetail,
  MemoryCaptureResult,
  MemoryEntry,
  MemoryOutcome,
  OpenRequest,
  OpenRequestStatus,
  SimilarDealsResponse,
  StressRun,
  UserAssumptionInput,
  WhatIfResult,
} from '../../types/dealIntelligence'
import { getJson, patchJson, postJson, request } from './client'

const base = (dealId: number) => `/api/v1/deals/${dealId}`

// Investigator
export const runInvestigation = (dealId: number, config: InvestigationConfigInput) =>
  postJson<InvestigationDetail>(`${base(dealId)}/investigations`, config)
export const listInvestigations = (dealId: number) => getJson<Investigation[]>(`${base(dealId)}/investigations`)
export const getInvestigation = (dealId: number, id: number) => getJson<InvestigationDetail>(`${base(dealId)}/investigations/${id}`)
export const updateFindingStatus = (dealId: number, findingId: number, status: Finding['status']) =>
  patchJson<Finding>(`${base(dealId)}/findings/${findingId}`, { status })

// Deal truth
export const runDealTruth = (dealId: number, useLlm: boolean) => postJson<DealTruthDashboard>(`${base(dealId)}/truth/run`, { use_llm: useLlm })
export const getDealTruth = (dealId: number) => getJson<DealTruthDashboard>(`${base(dealId)}/truth`)
export const listClaims = (dealId: number, status?: string) =>
  getJson<Claim[]>(`${base(dealId)}/truth/claims${status ? `?status=${encodeURIComponent(status)}` : ''}`)

// Meetings
export const listMeetings = (dealId: number) => getJson<Meeting[]>(`${base(dealId)}/meetings`)
export const getMeeting = (dealId: number, id: number) => getJson<MeetingDetail>(`${base(dealId)}/meetings/${id}`)
export const submitTranscript = (dealId: number, title: string, transcriptText: string, useLlm: boolean) =>
  postJson<MeetingDetail>(`${base(dealId)}/meetings/transcript`, { title, transcript_text: transcriptText, use_llm: useLlm })
export function uploadMeetingAudio(dealId: number, title: string, file: File, useLlm: boolean): Promise<MeetingDetail> {
  const form = new FormData()
  form.append('file', file)
  form.append('title', title)
  form.append('use_llm', String(useLlm))
  return request<MeetingDetail>(`${base(dealId)}/meetings/audio`, { method: 'POST', body: form })
}
export const renameSpeakers = (dealId: number, id: number, speakerMap: Record<string, string>) =>
  patchJson<MeetingDetail>(`${base(dealId)}/meetings/${id}/speakers`, { speaker_map: speakerMap })
export const meetingAction = (dealId: number, id: number, action: string, targetId?: number) =>
  postJson<MeetingActionResult>(`${base(dealId)}/meetings/${id}/actions`, { action, target_id: targetId ?? null })
export const updateOpenRequest = (dealId: number, requestId: number, status: OpenRequestStatus) =>
  patchJson<OpenRequest>(`${base(dealId)}/open-requests/${requestId}`, { status })

// Stress
export const runStress = (dealId: number, scenarioId: number, useLlm: boolean, dcf?: DcfAssumptionsInput | null) =>
  postJson<StressRun>(`${base(dealId)}/stress/run`, { scenario_id: scenarioId, use_llm: useLlm, dcf_assumptions: dcf ?? null })
export const listStressRuns = (dealId: number) => getJson<StressRun[]>(`${base(dealId)}/stress`)
export const stressWhatIf = (dealId: number, scenarioId: number, overrides: Record<string, string>) =>
  postJson<WhatIfResult>(`${base(dealId)}/stress/what-if`, { scenario_id: scenarioId, overrides })
export const stressApply = (dealId: number, scenarioId: number, overrides: Record<string, string>, name: string) =>
  postJson<WhatIfResult>(`${base(dealId)}/stress/apply`, { scenario_id: scenarioId, overrides, name })

// Memory
export const captureMemory = (dealId: number, share: boolean, assumptions: UserAssumptionInput[]) =>
  postJson<MemoryCaptureResult>(`${base(dealId)}/memory/capture`, { share_across_deals: share, assumptions })
export const listMemoryEntries = (dealId: number) => getJson<MemoryEntry[]>(`${base(dealId)}/memory/entries`)
export const getSimilarDeals = (dealId: number) => getJson<SimilarDealsResponse>(`${base(dealId)}/memory/similar`)
export const listOutcomes = (dealId: number) => getJson<MemoryOutcome[]>(`${base(dealId)}/memory/outcomes`)
export const recordOutcome = (
  dealId: number,
  payload: { category: string; metric: string; projected: string; actual: string; unit: string; cause?: string; shareable: boolean },
) => postJson<MemoryOutcome>(`${base(dealId)}/memory/outcomes`, payload)

// Aggregate
export const getDealKnowledge = (dealId: number) => getJson<DealKnowledge>(`${base(dealId)}/knowledge`)
