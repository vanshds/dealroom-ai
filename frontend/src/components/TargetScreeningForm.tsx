import type { ScreeningFormState } from '../pages/TargetScreeningPage'

interface TargetScreeningFormProps {
  value: ScreeningFormState
  onChange: (next: ScreeningFormState) => void
  onSubmit: () => void
  onClear: () => void
  isLoading: boolean
}

export function TargetScreeningForm({
  value,
  onChange,
  onSubmit,
  onClear,
  isLoading,
}: TargetScreeningFormProps) {
  return (
    <form
      className="company-filters"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <div className="filter-field filter-field-wide">
        <label htmlFor="screen-legal-name">Company name</label>
        <input
          id="screen-legal-name"
          type="text"
          placeholder="Partial company name"
          value={value.legal_name}
          onChange={(event) => onChange({ ...value, legal_name: event.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="screen-ticker">Ticker</label>
        <input
          id="screen-ticker"
          type="text"
          placeholder="Exact ticker"
          value={value.ticker}
          onChange={(event) => onChange({ ...value, ticker: event.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="screen-country">Country</label>
        <input
          id="screen-country"
          type="text"
          placeholder="e.g. US"
          maxLength={2}
          value={value.country}
          onChange={(event) => onChange({ ...value, country: event.target.value.toUpperCase() })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="screen-sector">Sector</label>
        <input
          id="screen-sector"
          type="text"
          placeholder="e.g. Industrials"
          value={value.sector}
          onChange={(event) => onChange({ ...value, sector: event.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="screen-industry">Industry</label>
        <input
          id="screen-industry"
          type="text"
          placeholder="e.g. Industrial Machinery"
          value={value.industry}
          onChange={(event) => onChange({ ...value, industry: event.target.value })}
        />
      </div>

      <div className="filter-field">
        <label htmlFor="screen-status">Public / Private</label>
        <select
          id="screen-status"
          value={value.is_public}
          onChange={(event) =>
            onChange({ ...value, is_public: event.target.value as ScreeningFormState['is_public'] })
          }
        >
          <option value="all">All</option>
          <option value="public">Public</option>
          <option value="private">Private</option>
        </select>
      </div>

      <div className="filter-actions">
        <button type="submit" className="btn-primary" disabled={isLoading}>
          {isLoading ? 'Applying...' : 'Apply Screen'}
        </button>
        <button type="button" className="btn-secondary" onClick={onClear} disabled={isLoading}>
          Clear
        </button>
      </div>
    </form>
  )
}
