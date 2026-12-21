import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, simulateSynergies } from '../lib/api'
import { formatCurrencyCompact as formatCurrency, formatPercent } from '../lib/financialFormat'
import { BarSeriesChart } from '../components/ui/charts/BarSeriesChart'
import { LineTrendChart } from '../components/ui/charts/LineTrendChart'
import type { SynergyCategory, SynergyItemInput, SynergySimulationResult } from '../types/synergy'
import './SynergySimulatorPage.css'

interface DraftItem {
  category: SynergyCategory
  name: string
  annual_run_rate_amount: string
  realization_percent: string
  realization_year: string
  tax_rate: string
}

const CATEGORIES: SynergyCategory[] = ['revenue', 'cost', 'headcount', 'procurement', 'other']

function emptyDraft(): DraftItem {
  return {
    category: 'cost',
    name: '',
    annual_run_rate_amount: '',
    realization_percent: '100',
    realization_year: '1',
    tax_rate: '',
  }
}

function draftToInput(draft: DraftItem): SynergyItemInput | null {
  if (!draft.name.trim() || !draft.annual_run_rate_amount) return null
  const realizationYear = Number.parseInt(draft.realization_year, 10)
  if (!Number.isFinite(realizationYear) || realizationYear < 1) return null
  return {
    category: draft.category,
    name: draft.name.trim(),
    annual_run_rate_amount: draft.annual_run_rate_amount,
    realization_percent: String(Number(draft.realization_percent || '0') / 100),
    realization_year: realizationYear,
    tax_rate: draft.tax_rate.trim() === '' ? null : String(Number(draft.tax_rate) / 100),
  }
}

export function SynergySimulatorPage() {
  const [projectionYears, setProjectionYears] = useState(3)
  const [drafts, setDrafts] = useState<DraftItem[]>([emptyDraft()])
  const [result, setResult] = useState<SynergySimulationResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  function updateDraft(index: number, patch: Partial<DraftItem>) {
    setDrafts((prev) => prev.map((d, i) => (i === index ? { ...d, ...patch } : d)))
  }

  function addDraft() {
    setDrafts((prev) => [...prev, emptyDraft()])
  }

  function removeDraft(index: number) {
    setDrafts((prev) => prev.filter((_, i) => i !== index))
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    const items = drafts.map(draftToInput).filter((i): i is SynergyItemInput => i !== null)
    if (items.length === 0) {
      setError('Add at least one synergy item with a name and annual run-rate amount.')
      return
    }

    setLoading(true)
    try {
      const response = await simulateSynergies(items, projectionYears)
      setResult(response)
    } catch (err) {
      setResult(null)
      setError(err instanceof ApiError ? `${err.message}` : 'Failed to simulate synergies.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="synergy-page">
      <header className="page-header">
        <Link to="/dashboard" className="back-link">
          ← Back
        </Link>
        <h1>Synergy Simulator</h1>
        <p className="page-description">
          Model revenue, cost, headcount, procurement, and other synergies with per-item realization
          ramps and tax effects. A synergy item without a tax rate is shown as unavailable
          (never silently zero) for its after-tax and cumulative figures.
        </p>
      </header>

      <form className="synergy-form" onSubmit={handleSubmit}>
        <div className="synergy-form-controls">
          <label className="projection-years-field">
            Projection years
            <input
              type="number"
              min={1}
              max={20}
              value={projectionYears}
              onChange={(e) => setProjectionYears(Number(e.target.value))}
            />
          </label>
        </div>

        <table className="synergy-items-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Name</th>
              <th>Annual run-rate ($)</th>
              <th>Realization %</th>
              <th>Realization year</th>
              <th>Tax rate % (optional)</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {drafts.map((draft, index) => (
              <tr key={index}>
                <td>
                  <select
                    value={draft.category}
                    onChange={(e) => updateDraft(index, { category: e.target.value as SynergyCategory })}
                  >
                    {CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <input
                    type="text"
                    placeholder="e.g. Facilities consolidation"
                    value={draft.name}
                    onChange={(e) => updateDraft(index, { name: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="number"
                    min={0}
                    value={draft.annual_run_rate_amount}
                    onChange={(e) => updateDraft(index, { annual_run_rate_amount: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={draft.realization_percent}
                    onChange={(e) => updateDraft(index, { realization_percent: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="number"
                    min={1}
                    value={draft.realization_year}
                    onChange={(e) => updateDraft(index, { realization_year: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    placeholder="unavailable"
                    value={draft.tax_rate}
                    onChange={(e) => updateDraft(index, { tax_rate: e.target.value })}
                  />
                </td>
                <td>
                  <button
                    type="button"
                    className="remove-item-button"
                    onClick={() => removeDraft(index)}
                    disabled={drafts.length === 1}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="synergy-form-actions">
          <button type="button" onClick={addDraft} className="secondary-button">
            + Add synergy item
          </button>
          <button type="submit" disabled={loading} className="primary-button">
            {loading ? 'Simulating…' : 'Run simulation'}
          </button>
        </div>

        {error && <p className="error-message">{error}</p>}
      </form>

      {result && (
        <section className="synergy-results">
          <h2>Aggregate reconciliation</h2>
          <table className="synergy-results-table">
            <thead>
              <tr>
                <th>Year</th>
                <th>Realized synergy (pretax)</th>
                <th>Tax-effected synergy</th>
              </tr>
            </thead>
            <tbody>
              {result.total_realized_synergy_by_year.map((realized, i) => {
                const taxEffected = result.total_tax_effected_synergy_by_year[i]
                return (
                  <tr key={i}>
                    <td>{i + 1}</td>
                    <td>{formatCurrency(realized.value)}</td>
                    <td className={taxEffected.value === null ? 'unavailable-cell' : ''}>
                      {taxEffected.value === null ? `Unavailable — ${taxEffected.reason}` : formatCurrency(taxEffected.value)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>

          <h2>Realization ramp</h2>
          <BarSeriesChart
            groups={result.total_realized_synergy_by_year.map((realized, i) => {
              const taxEffected = result.total_tax_effected_synergy_by_year[i]
              const bars: { name: string; value: number; className?: string }[] = []
              if (realized.value !== null) bars.push({ name: 'Gross', value: Number(realized.value), className: 'chart-bar-secondary' })
              if (taxEffected.value !== null) bars.push({ name: 'After-tax', value: Number(taxEffected.value) })
              return { label: `Y${i + 1}`, bars }
            })}
          />

          <h2>Cumulative synergy (after-tax)</h2>
          <LineTrendChart
            points={(() => {
              // Sum each item's cumulative after-tax synergy per year to get the aggregate cumulative curve.
              const years = Math.max(0, ...result.items.map((item) => item.years.length))
              return Array.from({ length: years }, (_, i) => {
                let total: number | null = null
                for (const item of result.items) {
                  const v = item.years[i]?.cumulative_tax_effected_synergy.value
                  if (v !== null) total = (total ?? 0) + Number(v)
                }
                return { label: `Y${i + 1}`, value: total }
              })
            })()}
          />

          <h2>Run-rate by category</h2>
          <ul className="category-totals">
            {Object.entries(result.total_run_rate_by_category).map(([category, amount]) => (
              <li key={category}>
                <span className="category-label">{category}</span>
                <span>{formatCurrency(amount)}</span>
              </li>
            ))}
          </ul>

          <h2>Per-item detail</h2>
          {result.items.map((item, itemIndex) => (
            <div key={itemIndex} className="synergy-item-detail">
              <h3>
                {item.name} <span className="item-category-tag">{item.category}</span>
              </h3>
              <p className="item-assumptions">
                Run-rate {formatCurrency(item.annual_run_rate_amount)} · Realization {formatPercent(item.realization_percent)}{' '}
                by year {item.realization_year} · Tax rate{' '}
                {item.tax_rate === null ? 'not provided' : formatPercent(item.tax_rate)}
              </p>
              <table className="synergy-results-table">
                <thead>
                  <tr>
                    <th>Year</th>
                    <th>Ramp %</th>
                    <th>Gross synergy</th>
                    <th>Realized synergy</th>
                    <th>Tax-effected</th>
                    <th>Cumulative (after-tax)</th>
                  </tr>
                </thead>
                <tbody>
                  {item.years.map((year) => (
                    <tr key={year.year}>
                      <td>{year.year}</td>
                      <td>{formatPercent(year.realized_fraction)}</td>
                      <td>{formatCurrency(year.annual_gross_synergy)}</td>
                      <td>{formatCurrency(year.annual_realized_synergy)}</td>
                      <td className={year.tax_effected_synergy.value === null ? 'unavailable-cell' : ''}>
                        {year.tax_effected_synergy.value === null
                          ? `Unavailable — ${year.tax_effected_synergy.reason}`
                          : formatCurrency(year.tax_effected_synergy.value)}
                      </td>
                      <td className={year.cumulative_tax_effected_synergy.value === null ? 'unavailable-cell' : ''}>
                        {year.cumulative_tax_effected_synergy.value === null
                          ? 'Unavailable'
                          : formatCurrency(year.cumulative_tax_effected_synergy.value)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </section>
      )}
    </div>
  )
}
