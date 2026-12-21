import type {
  DealDocument,
  DealDocumentListResponse,
  DocumentChunkRead,
  DocumentPageRead,
  DocumentType,
} from '../../types/documents'
import { ApiError, getJson, postJson } from './client'

const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export async function listDocuments(params: {
  company_id?: number
  document_type?: DocumentType
  deal_id?: number
  page?: number
  page_size?: number
}): Promise<DealDocumentListResponse> {
  const query = new URLSearchParams()
  if (params.company_id) query.set('company_id', String(params.company_id))
  if (params.document_type) query.set('document_type', params.document_type)
  if (params.deal_id) query.set('deal_id', String(params.deal_id))
  if (params.page) query.set('page', String(params.page))
  if (params.page_size) query.set('page_size', String(params.page_size))
  const queryString = query.toString()
  return getJson(`/api/v1/documents${queryString ? `?${queryString}` : ''}`)
}

export async function getDocument(documentId: number): Promise<DealDocument> {
  return getJson(`/api/v1/documents/${documentId}`)
}

export async function uploadDocument(params: {
  file: File
  companyId: number
  documentType: DocumentType
  title: string
  source?: string
  dealId?: number
}): Promise<DealDocument> {
  const form = new FormData()
  form.append('file', params.file)
  form.append('company_id', String(params.companyId))
  form.append('document_type', params.documentType)
  form.append('title', params.title)
  if (params.source) form.append('source', params.source)
  if (params.dealId) form.append('deal_id', String(params.dealId))

  const response = await fetch(`${API_BASE_URL}/api/v1/documents`, { method: 'POST', body: form })
  if (!response.ok) {
    let detail: unknown
    try {
      detail = (await response.json())?.detail
    } catch {
      detail = undefined
    }
    throw new ApiError(response.status, `Upload failed with ${response.status}`, detail)
  }
  return response.json()
}

export async function processDocument(documentId: number): Promise<DealDocument> {
  return postJson(`/api/v1/documents/${documentId}/process`)
}

export async function getDocumentPages(documentId: number): Promise<DocumentPageRead[]> {
  return getJson(`/api/v1/documents/${documentId}/pages`)
}

export async function getDocumentChunks(documentId: number): Promise<DocumentChunkRead[]> {
  return getJson(`/api/v1/documents/${documentId}/chunks`)
}
