// Mirrors backend/app/schemas/deal_document.py, document_extraction.py, document_chunk.py, document_retrieval.py.

export type DocumentType =
  | 'annual_report'
  | 'earnings_call'
  | 'investor_presentation'
  | 'merger_agreement'
  | 'management_presentation'
  | 'due_diligence'
  | 'other'

export type DocumentStatus = 'uploaded' | 'processing' | 'processed' | 'failed'

export interface DealDocument {
  id: number
  company_id: number
  deal_id: number | null
  document_type: DocumentType
  title: string
  file_name: string
  file_hash: string
  mime_type: string
  file_size: number
  source: string | null
  source_reference: string | null
  status: DocumentStatus
  failure_reason: string | null
  uploaded_at: string
  processed_at: string | null
  created_at: string
  updated_at: string
}

export interface DealDocumentListResponse {
  items: DealDocument[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface DocumentPageRead {
  id: number
  document_id: number
  page_number: number
  text: string
  character_count: number
  extraction_status: string
  extraction_error: string | null
}

export interface DocumentChunkRead {
  id: number
  document_id: number
  chunk_index: number
  page_start: number
  page_end: number
  text: string
  character_count: number
  token_count: number | null
  chunk_hash: string
}
