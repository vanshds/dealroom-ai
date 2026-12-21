import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getCompany, getCompanyFinancials, listDocuments } from '../lib/api'
import type { Company } from '../types/company'
import './CompanyDetailPage.css'

type LoadState = 'loading' | 'ready' | 'not-found' | 'error'

export function CompanyDetailPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const [company, setCompany] = useState<Company | null>(null)
  const [periodCount, setPeriodCount] = useState<number | null>(null)
  const [documentCount, setDocumentCount] = useState<number | null>(null)
  const [state, setState] = useState<LoadState>('loading')

  useEffect(() => {
    const id = Number(companyId)
    if (!companyId || Number.isNaN(id)) {
      setState('not-found')
      return
    }

    let cancelled = false
    setState('loading')

    getCompany(id)
      .then((result) => {
        if (cancelled) return
        setCompany(result)
        setState('ready')
        getCompanyFinancials(id).then((f) => !cancelled && setPeriodCount(f.periods.length)).catch(() => {})
        listDocuments({ company_id: id, page_size: 1 }).then((d) => !cancelled && setDocumentCount(d.total)).catch(() => {})
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setState(error instanceof ApiError && error.status === 404 ? 'not-found' : 'error')
      })

    return () => {
      cancelled = true
    }
  }, [companyId])

  return (
    <div className="company-detail-page">
      <Link to="/companies" className="back-link">
        &larr; Back to Company Intelligence
      </Link>

      {state === 'loading' && <p className="state-message">Loading company...</p>}

      {state === 'not-found' && (
        <p className="state-message state-message-error">
          This company could not be found. It may have been removed, or the link may be incorrect.
        </p>
      )}

      {state === 'error' && (
        <p className="state-message state-message-error">
          Could not load this company. Please try again.
        </p>
      )}

      {state === 'ready' && company && (
        <>
          <header className="detail-header">
            <h1>{company.legal_name}</h1>
            <span className={`status-badge ${company.is_public ? 'status-public' : 'status-private'}`}>
              {company.is_public ? 'Public' : 'Private'}
            </span>
          </header>

          <dl className="detail-grid">
            <div className="detail-field">
              <dt>Ticker</dt>
              <dd>{company.ticker ?? '—'}</dd>
            </div>
            <div className="detail-field">
              <dt>Exchange</dt>
              <dd>{company.exchange ?? '—'}</dd>
            </div>
            <div className="detail-field">
              <dt>Country</dt>
              <dd>{company.country}</dd>
            </div>
            <div className="detail-field">
              <dt>Sector</dt>
              <dd>{company.sector ?? '—'}</dd>
            </div>
            <div className="detail-field">
              <dt>Industry</dt>
              <dd>{company.industry ?? '—'}</dd>
            </div>
            <div className="detail-field">
              <dt>Currency</dt>
              <dd>{company.currency}</dd>
            </div>
            <div className="detail-field">
              <dt>Website</dt>
              <dd>
                {company.website ? (
                  <a href={company.website} target="_blank" rel="noreferrer">
                    {company.website}
                  </a>
                ) : (
                  '—'
                )}
              </dd>
            </div>
            <div className="detail-field detail-field-full">
              <dt>Description</dt>
              <dd>{company.description ?? '—'}</dd>
            </div>
          </dl>

          <section className="detail-workspace">
            <h2>Company Workspace</h2>
            <dl className="detail-grid">
              <div className="detail-field">
                <dt>Available financial periods</dt>
                <dd>{periodCount === null ? 'Loading…' : periodCount}</dd>
              </div>
              <div className="detail-field">
                <dt>Documents uploaded</dt>
                <dd>{documentCount === null ? 'Loading…' : documentCount}</dd>
              </div>
            </dl>
            <nav className="workspace-links">
              <Link to={`/companies/${company.id}/financials`}>Financials</Link>
              <Link to={`/companies/${company.id}/analysis`}>Financial Analysis</Link>
              <Link to={`/companies/${company.id}/comps`}>Comparable Companies</Link>
              <Link to={`/companies/${company.id}/valuation`}>Valuation</Link>
              <Link to={`/companies/${company.id}/documents`}>Documents</Link>
              <Link to={`/companies/${company.id}/due-diligence`}>Due Diligence</Link>
              <Link to={`/companies/${company.id}/deal-analyst`}>Deal Analyst</Link>
            </nav>
            <Link to={`/deal-room/new?targetCompanyId=${company.id}`} className="primary-button create-deal-button">
              + Create Deal (target: {company.legal_name})
            </Link>
          </section>
        </>
      )}
    </div>
  )
}
