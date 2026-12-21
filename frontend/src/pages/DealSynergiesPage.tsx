import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { ErrorState, LoadingState, Unavailable } from '../components/ui/StateViews'
import { ApiError, simulateSynergies } from '../lib/api'
import { getDeal, updateDeal, type DealDraft } from '../lib/dealStore'
import { formatCurrencyCompact } from '../lib/financialFormat'
import type { SynergyCategory, SynergyItemInput, SynergySimulationResult } from '../types/synergy'
import './DealScenariosPage.css'
import './SynergySimulatorPage.css'

const CATEGORIES: SynergyCategory[] = ['revenue', 'cost', 'headcount', 'procurement', 'other']

function emptyItem(): SynergyItemInput {
  return { category: 'cost', name: '', annual_run_rate_amount: '0', realization_percent: '1', realization_year: 1, tax_rate: null }
}

export function DealSynergiesPage() {
  const { dealId } = useParams<{ dealId: string }>()
  const [deal, setDeal] = useState<DealDraft | null | undefined>(undefined)
  const [items, setItems] = useState<SynergyItemInput[]>([emptyItem()])
  const [projectionYears, setProjectionYears] = useState(3)
  const [result, setResult] = useState<SynergySimulationResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    const d = dealId ? getDeal(dealId) ?? null : null
    setDeal(d)
    if (d?.synergyItems?.length) setItems(d.synergyItems)
    if (d?.synergyProjectionYears) setProjectionYears(d.synergyProjectionYears)
  }, [dealId])

  function updateItem(index: number, patch: Partial<SynergyItemInput>) {
    setItems((prev) => prev.map((it, i) => (i === index ? { ...it, ...patch } : it)))
  }

  async function handleRun() {
    if (!deal) return
    setError(null)
    setLoading(true)
    try {
      const valid = items.filter((it) => it.name.trim() && Number(it.annual_run_rate_amount) > 0)
      const r = await simulateSynergies(valid, projectionYears)
      setResult(r)
      if (dealId) updateDeal(dealId, { synergyItems: items, synergyProjectionYears: projectionYears })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to simulate synergies.')
    } finally {
      setLoading(false)
    }
  }

  if (deal === undefined) return <LoadingState />
  if (deal === null) return <ErrorState title="Deal not found" description="This deal draft doesn't exist in this browser's saved deals." />

  return (
    <div className="scenarios-page">
      <header className="page-header">
        <Link to="/deals" className="back-link">← Deals</Link>
        <h1>{deal.name} — Synergies</h1>
        <p className="page-description">Calculated live by the backend (M5) — the browser never computes a synergy figure.</p>
      </header>

      <Card title="Synergy items">
        <label className="years-label">
          Projection years
          <input type="number" min={1} max={20} value={projectionYears} onChange={(e) => setProjectionYears(Number(e.target.value))} />
        </label>
        <table className="synergy-items-table">
          <thead>
            <tr><th>Category</th><th>Name</th><th>Run-rate</th><th>Realization %</th><th>Year</th><th>Tax %</th></tr>
          </thead>
          <tbody>
            {items.map((item, i) => (
              <tr key={i}>
                <td>
                  <select value={item.category} onChange={(e) => updateItem(i, { category: e.target.value as SynergyCategory })}>
                    {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </td>
                <td><input value={item.name} onChange={(e) => updateItem(i, { name: e.target.value })} /></td>
                <td><input type="number" value={item.annual_run_rate_amount} onChange={(e) => updateItem(i, { annual_run_rate_amount: e.target.value })} /></td>
                <td><input type="number" value={Number(item.realization_percent) * 100} onChange={(e) => updateItem(i, { realization_percent: String(Number(e.target.value) / 100) })} /></td>
                <td><input type="number" min={1} value={item.realization_year} onChange={(e) => updateItem(i, { realization_year: Number(e.target.value) })} /></td>
                <td><input type="number" placeholder="unavailable" value={item.tax_rate ? Number(item.tax_rate) * 100 : ''} onChange={(e) => updateItem(i, { tax_rate: e.target.value ? String(Number(e.target.value) / 100) : null })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="synergy-actions">
          <button type="button" onClick={() => setItems((prev) => [...prev, emptyItem()])}>+ Add item</button>
          <button type="button" className="primary-button" onClick={handleRun} disabled={loading}>{loading ? 'Simulating…' : 'Run simulation'}</button>
        </div>
        {error && <p className="error-message">{error}</p>}
      </Card>

      {result && (
        <Card title="Year-by-year synergy ramp">
          <table className="sensitivity-table">
            <thead><tr><th>Year</th><th>Realized (pretax)</th><th>Tax-effected</th></tr></thead>
            <tbody>
              {result.total_realized_synergy_by_year.map((r, i) => {
                const taxed = result.total_tax_effected_synergy_by_year[i]
                return (
                  <tr key={i}>
                    <td>{i + 1}</td>
                    <td>{r.value !== null ? formatCurrencyCompact(r.value) : <Unavailable reason={r.reason} />}</td>
                    <td>{taxed.value !== null ? formatCurrencyCompact(taxed.value) : <Unavailable reason={taxed.reason} />}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}
