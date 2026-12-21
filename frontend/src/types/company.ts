// Mirrors backend/app/schemas/company.py - keep in sync with the API.

export interface Company {
  id: number
  legal_name: string
  ticker: string | null
  exchange: string | null
  country: string
  sector: string | null
  industry: string | null
  description: string | null
  website: string | null
  currency: string
  is_public: boolean
  created_at: string
  updated_at: string
  source: string | null
  source_company_id: string | null
}

export interface CompanyListResponse {
  items: Company[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface CompanyFilters {
  /** Single free-text search box term: legal name OR ticker, partial, case-insensitive. */
  q?: string
  legal_name?: string
  ticker?: string
  country?: string
  sector?: string
  industry?: string
  is_public?: boolean
}

export interface ScreeningCriteria {
  legal_name: string | null
  ticker: string | null
  country: string | null
  sector: string | null
  industry: string | null
  is_public: boolean | null
}

export interface ScreeningRequest {
  criteria: ScreeningCriteria
  page: number
  page_size: number
}

export interface ScreeningResponse extends CompanyListResponse {
  criteria: ScreeningCriteria
}
