export interface CompanyFilterFormState {
  legal_name: string
  country: string
  sector: string
  industry: string
  is_public: 'all' | 'public' | 'private'
}

export const EMPTY_COMPANY_FILTERS: CompanyFilterFormState = {
  legal_name: '',
  country: '',
  sector: '',
  industry: '',
  is_public: 'all',
}

interface CompanyFiltersProps {
  value: CompanyFilterFormState
  onChange: (next: CompanyFilterFormState) => void
  onSubmit: () => void
  onClear: () => void
}

export function CompanyFilters({ value, onChange, onSubmit, onClear }: CompanyFiltersProps) {
  return (
    <form
      className="company-filters"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <div className="filter-field filter-field-wide">
        <label htmlFor="filter-legal-name">Company name</label>
        <input
          id="filter-legal-name"
          type="text"
          placeholder="Search by company name..."
          value={value.legal_name}
          onChange={(e) => onChange({ ...value, legal_name: e.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="filter-country">Country</label>
        <input
          id="filter-country"
          type="text"
          placeholder="e.g. US"
          maxLength={2}
          value={value.country}
          onChange={(e) => onChange({ ...value, country: e.target.value.toUpperCase() })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="filter-sector">Sector</label>
        <input
          id="filter-sector"
          type="text"
          placeholder="e.g. Industrials"
          value={value.sector}
          onChange={(e) => onChange({ ...value, sector: e.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="filter-industry">Industry</label>
        <input
          id="filter-industry"
          type="text"
          placeholder="e.g. Industrial Machinery"
          value={value.industry}
          onChange={(e) => onChange({ ...value, industry: e.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="filter-is-public">Status</label>
        <select
          id="filter-is-public"
          value={value.is_public}
          onChange={(e) => onChange({ ...value, is_public: e.target.value as CompanyFilterFormState['is_public'] })}
        >
          <option value="all">All</option>
          <option value="public">Public</option>
          <option value="private">Private</option>
        </select>
      </div>

      <div className="filter-actions">
        <button type="submit" className="btn-primary">
          Search
        </button>
        <button type="button" className="btn-secondary" onClick={onClear}>
          Clear
        </button>
      </div>
    </form>
  )
}
