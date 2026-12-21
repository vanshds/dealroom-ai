import type {
  CategoryAnalysisResult,
  DDCategory,
  DDChecklistResult,
  DDSummaryResult,
  DocumentComparisonResult,
  DueDiligenceAnswer,
  FollowUpQuestion,
  RiskExtractionResult,
} from '../../types/dueDiligence'
import { postJson } from './client'

export interface DueDiligenceFilters {
  document_type?: string | null
  document_id?: number | null
  top_k?: number
}

export async function askQuestion(
  companyId: number,
  question: string,
  filters: DueDiligenceFilters = {},
): Promise<DueDiligenceAnswer> {
  return postJson('/api/v1/due-diligence/ask', {
    company_id: companyId,
    question,
    document_type: filters.document_type ?? null,
    document_id: filters.document_id ?? null,
    top_k: filters.top_k ?? 10,
  })
}

export async function analyzeCategory(
  companyId: number,
  category: DDCategory,
  filters: DueDiligenceFilters = {},
): Promise<CategoryAnalysisResult> {
  return postJson('/api/v1/due-diligence/analyze', {
    company_id: companyId,
    category,
    document_type: filters.document_type ?? null,
    document_id: filters.document_id ?? null,
    top_k: filters.top_k ?? 10,
  })
}

export async function extractRisks(companyId: number, filters: DueDiligenceFilters = {}): Promise<RiskExtractionResult> {
  return postJson('/api/v1/due-diligence/risks', {
    company_id: companyId,
    document_type: filters.document_type ?? null,
    document_id: filters.document_id ?? null,
    top_k: filters.top_k ?? 20,
  })
}

export async function compareDocuments(
  companyId: number,
  documentIdA: number,
  documentIdB: number,
): Promise<DocumentComparisonResult> {
  return postJson('/api/v1/due-diligence/compare', {
    company_id: companyId,
    document_id_a: documentIdA,
    document_id_b: documentIdB,
  })
}

export async function getChecklist(companyId: number, documentType?: string | null): Promise<DDChecklistResult> {
  return postJson('/api/v1/due-diligence/checklist', { company_id: companyId, document_type: documentType ?? null })
}

export async function getSummary(companyId: number, documentType?: string | null): Promise<DDSummaryResult> {
  return postJson('/api/v1/due-diligence/summary', { company_id: companyId, document_type: documentType ?? null })
}

export async function getFollowups(
  companyId: number,
  documentType?: string | null,
): Promise<{ company_id: number; questions: FollowUpQuestion[] }> {
  return postJson('/api/v1/due-diligence/followups', { company_id: companyId, document_type: documentType ?? null })
}
