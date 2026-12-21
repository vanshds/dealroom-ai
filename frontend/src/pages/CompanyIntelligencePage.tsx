import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ApiError, getCompanies } from '../lib/api'
import { CompanyFilters, EMPTY_COMPANY_FILTERS, type CompanyFilterFormState } from '../components/CompanyFilters'
import { CompanyTable } from '../components/CompanyTable'
import { Pagination } from '../components/Pagination'
import type { Company } from '../types/company'
import './CompanyIntelligencePage.css'

const PAGE_SIZE = 20

type LoadState = 'loading' | 'ready' | 'error'

const GOTO_LABELS: Record<string, string> = {
  financials: 'Financials',
  valuation: 'Valuation',
  documents: 'Documents',
  'due-diligence': 'Due Diligence',
  'deal-analyst': 'Deal Analyst',
}

function toApiFilters(form: CompanyFilterFormState) {
  return {
    legal_name: form.legal_name.trim() || undefined,
    country: form.country.trim() || undefined,
    sector: form.sector.trim() || undefined,
    industry: form.industry.trim() || undefined,
    is_public: form.is_public === 'all' ? undefined : form.is_public === 'public',
  }
}

export function CompanyIntelligencePage() {
  const [searchParams] = useSearchParams()
  const goto = searchParams.get('goto')
  const gotoLabel = goto ? GOTO_LABELS[goto] : undefined
  const linkSuffix = goto && GOTO_LABELS[goto] ? `/${goto}` : ''

  const [filterForm, setFilterForm] = useState<CompanyFilterFormState>(EMPTY_COMPANY_FILTERS)
  const [appliedFilters, setAppliedFilters] = useState<CompanyFilterFormState>(EMPTY_COMPANY_FILTERS)
  const [page, setPage] = useState(1)

  const [companies, setCompanies] = useState<Company[]>([])
  const [total, setTotal] = useState(0)
  const [pages, setPages] = useState(0)
  const [state, setState] = useState<LoadState>('loading')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setState('loading')
    setErrorMessage(null)

    getCompanies({ ...toApiFilters(appliedFilters), page, page_size: PAGE_SIZE })
      .then((response) => {
        if (cancelled) return
        setCompanies(response.items)
        setTotal(response.total)
        setPages(response.pages)
        setState('ready')
      })
      .catch((error: unknown) => {
        if (cancelled) return
        const message =
          error instanceof ApiError
            ? `Could not load companies (${error.status}).`
            : 'Could not reach the DealRoom AI backend.'
        setErrorMessage(message)
        setState('error')
      })

    return () => {
      cancelled = true
    }
  }, [appliedFilters, page])

  const handleSearch = () => {
    setPage(1)
    setAppliedFilters(filterForm)
  }

  const handleClear = () => {
    setFilterForm(EMPTY_COMPANY_FILTERS)
    setAppliedFilters(EMPTY_COMPANY_FILTERS)
    setPage(1)
  }

  return (
    <div className="company-intelligence-page">
      <header className="page-header">
        <h1>Company Intelligence</h1>
        <p className="page-description">
          Search and analyze companies in the DealRoom AI database - the starting point for target
          screening and deal research.
        </p>
      </header>

      {gotoLabel && (
        <p className="goto-banner">
          Select a company below to open its <strong>{gotoLabel}</strong>.
        </p>
      )}

      <CompanyFilters
        value={filterForm}
        onChange={setFilterForm}
        onSubmit={handleSearch}
        onClear={handleClear}
      />

      <section className="results-section">
        {state === 'loading' && <p className="state-message" role="status">Loading companies...</p>}

        {state === 'error' && (
          <p className="state-message state-message-error" role="alert">{errorMessage}</p>
        )}

        {state === 'ready' && companies.length === 0 && (
          <p className="state-message" role="status">No companies match these filters.</p>
        )}

        {state === 'ready' && companies.length > 0 && (
          <>
            <div className="table-scroll">
              <CompanyTable companies={companies} linkSuffix={linkSuffix} />
            </div>
            <Pagination page={page} pages={pages} total={total} onPageChange={setPage} />
          </>
        )}
      </section>
    </div>
  )
}
