import { useEffect, useRef, useState } from 'react'
import { getCompany, getCompanies } from '../lib/api'
import type { Company } from '../types/company'
import './CompanySearchSelect.css'

const MIN_QUERY_LENGTH = 2
const DEBOUNCE_MS = 250
const RESULT_PAGE_SIZE = 25

/**
 * Server-side searchable company picker. Never assumes the first API page
 * is the whole universe (that was the bug: a plain <select> loaded 100
 * companies once and anything past that, e.g. Microsoft, was unfindable).
 * Every keystroke (after a short debounce) re-queries the backend's `q`
 * search across the full company table.
 */
export function CompanySearchSelect({
  value,
  onChange,
  label,
  excludeCompanyId,
}: {
  value: Company | null
  onChange: (company: Company | null) => void
  label: string
  /** Hide this company from results - used so buyer/target pickers can't both select the same company. */
  excludeCompanyId?: number
}) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Company[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current)

    const trimmed = query.trim()
    if (trimmed.length < MIN_QUERY_LENGTH) {
      setResults(null)
      setError(null)
      return
    }

    setLoading(true)
    debounceRef.current = setTimeout(() => {
      getCompanies({ q: trimmed, page_size: RESULT_PAGE_SIZE })
        .then((r) => {
          setResults(r.items.filter((c) => c.id !== excludeCompanyId))
          setError(null)
        })
        .catch(() => setError('Search failed. Try again.'))
        .finally(() => setLoading(false))
    }, DEBOUNCE_MS)

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current)
    }
  }, [query, excludeCompanyId])

  function handleSelect(company: Company) {
    onChange(company)
    setQuery('')
    setResults(null)
    setOpen(false)
  }

  function handleClear() {
    onChange(null)
    setQuery('')
    setResults(null)
  }

  return (
    <div className="company-search-select" ref={containerRef}>
      <label>{label}</label>
      {value ? (
        <div className="company-search-selected">
          <span>{value.legal_name} {value.ticker ? `(${value.ticker})` : ''}</span>
          <button type="button" onClick={handleClear} aria-label={`Clear ${label}`}>
            Change
          </button>
        </div>
      ) : (
        <>
          <input
            type="text"
            role="combobox"
            aria-expanded={open}
            aria-autocomplete="list"
            placeholder="Search by name or ticker (min 2 characters)…"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setOpen(true)
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setOpen(false)
            }}
          />
          {open && query.trim().length >= MIN_QUERY_LENGTH && (
            <ul className="company-search-results" role="listbox">
              {loading && <li className="company-search-status">Searching…</li>}
              {!loading && error && <li className="company-search-status company-search-error">{error}</li>}
              {!loading && !error && results !== null && results.length === 0 && (
                <li className="company-search-status">No companies match "{query.trim()}".</li>
              )}
              {!loading &&
                !error &&
                results?.map((company) => (
                  <li key={company.id} role="option" aria-selected={false}>
                    <button type="button" onClick={() => handleSelect(company)}>
                      <span className="company-search-name">{company.legal_name}</span>
                      <span className="company-search-meta">
                        {company.ticker ?? '—'} · {company.exchange ?? company.country}
                      </span>
                    </button>
                  </li>
                ))}
            </ul>
          )}
          {open && query.trim().length > 0 && query.trim().length < MIN_QUERY_LENGTH && (
            <div className="company-search-hint">Type at least {MIN_QUERY_LENGTH} characters to search.</div>
          )}
        </>
      )}
    </div>
  )
}

/** Resolves a company by id for prefilling from a query param - the search
 * box itself never needs to have "seen" this company in a result page. */
export async function resolveCompanyById(id: number): Promise<Company | null> {
  try {
    return await getCompany(id)
  } catch {
    return null
  }
}
