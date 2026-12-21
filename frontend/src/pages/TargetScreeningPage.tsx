import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { TargetScreeningForm } from '../components/TargetScreeningForm'
import { CompanyTable } from '../components/CompanyTable'
import { Pagination } from '../components/Pagination'
import { ApiError, screenCompanies } from '../lib/api'
import type { Company, ScreeningCriteria } from '../types/company'
import './CompanyIntelligencePage.css'
import './TargetScreeningPage.css'

const PAGE_SIZE = 20

type ScreeningStatus = 'all' | 'public' | 'private'
type LoadState = 'loading' | 'ready' | 'error'

export interface ScreeningFormState {
  legal_name: string
  ticker: string
  country: string
  sector: string
  industry: string
  is_public: ScreeningStatus
}

const EMPTY_SCREENING_FORM: ScreeningFormState = {
  legal_name: '',
  ticker: '',
  country: '',
  sector: '',
  industry: '',
  is_public: 'all',
}

function toCriteria(form: ScreeningFormState): ScreeningCriteria {
  return {
    legal_name: form.legal_name.trim() || null,
    ticker: form.ticker.trim() || null,
    country: form.country.trim() || null,
    sector: form.sector.trim() || null,
    industry: form.industry.trim() || null,
    is_public: form.is_public === 'all' ? null : form.is_public === 'public',
  }
}

function describeCriteria(criteria: ScreeningCriteria): string {
  const entries: string[] = []
  if (criteria.legal_name) entries.push(`Company name contains "${criteria.legal_name}"`)
  if (criteria.ticker) entries.push(`Ticker = ${criteria.ticker}`)
  if (criteria.country) entries.push(`Country = ${criteria.country}`)
  if (criteria.sector) entries.push(`Sector = ${criteria.sector}`)
  if (criteria.industry) entries.push(`Industry = ${criteria.industry}`)
  if (criteria.is_public !== null) entries.push(`Status = ${criteria.is_public ? 'Public' : 'Private'}`)
  return entries.length > 0 ? entries.join(' AND ') : 'All companies'
}

export function TargetScreeningPage() {
  const [form, setForm] = useState<ScreeningFormState>(EMPTY_SCREENING_FORM)
  const [appliedCriteria, setAppliedCriteria] = useState<ScreeningCriteria>(toCriteria(EMPTY_SCREENING_FORM))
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

    screenCompanies({ criteria: appliedCriteria, page, page_size: PAGE_SIZE })
      .then((response) => {
        if (cancelled) return
        setCompanies(response.items)
        setTotal(response.total)
        setPages(response.pages)
        setState('ready')
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setCompanies([])
        setTotal(0)
        setPages(0)
        setErrorMessage(
          error instanceof ApiError
            ? `Could not apply screening criteria (${error.status}).`
            : 'Could not reach the DealRoom AI backend.',
        )
        setState('error')
      })

    return () => {
      cancelled = true
    }
  }, [appliedCriteria, page])

  const handleApply = () => {
    setPage(1)
    setAppliedCriteria(toCriteria(form))
  }

  const handleClear = () => {
    setForm(EMPTY_SCREENING_FORM)
    setAppliedCriteria(toCriteria(EMPTY_SCREENING_FORM))
    setPage(1)
  }

  return (
    <div className="company-intelligence-page target-screening-page">
      <Link to="/dashboard" className="screening-home-link">
        ← DealRoom AI
      </Link>
      <header className="page-header">
        <p className="page-eyebrow">Deterministic screening</p>
        <h1>Target Screening</h1>
        <p className="page-description">
          Define acquisition criteria and identify companies that match the available company data.
          Criteria are combined using AND logic; a match is not an investment recommendation.
        </p>
      </header>

      <TargetScreeningForm
        value={form}
        onChange={setForm}
        onSubmit={handleApply}
        onClear={handleClear}
        isLoading={state === 'loading'}
      />

      <section className="results-section">
        {state === 'loading' && <p className="state-message" role="status">Applying screening criteria...</p>}

        {state === 'error' && (
          <p className="state-message state-message-error" role="alert">{errorMessage}</p>
        )}

        {state === 'ready' && (
          <>
            <p className="screening-result-summary">
              {total} {total === 1 ? 'company matches' : 'companies match'} screening criteria.
            </p>
            <p className="screening-criteria">Matches screening criteria: {describeCriteria(appliedCriteria)}</p>
            {companies.length === 0 ? (
              <p className="state-message" role="status">No companies match these criteria.</p>
            ) : (
              <>
                <div className="table-scroll">
                  <CompanyTable companies={companies} />
                </div>
                <Pagination page={page} pages={pages} total={total} onPageChange={setPage} />
              </>
            )}
          </>
        )}
      </section>
    </div>
  )
}
