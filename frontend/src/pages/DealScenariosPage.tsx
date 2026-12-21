import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { ErrorState, LoadingState, Unavailable } from '../components/ui/StateViews'
import { ApiError, runScenarioSensitivity } from '../lib/api'
import { getDeal, type DealDraft } from '../lib/dealStore'
import type { ScenarioSensitivityResult } from '../types/dealScenario'
import './DealScenariosPage.css'

export function DealScenariosPage() {
  const { dealId } = useParams<{ dealId: string }>()
  const [deal, setDeal] = useState<DealDraft | null | undefined>(undefined)
  const [offerPrices, setOfferPrices] = useState('40,50,60')
  const [synergyRealizations, setSynergyRealizations] = useState('0,50,100')
  const [result, setResult] = useState<ScenarioSensitivityResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    setDeal(dealId ? getDeal(dealId) ?? null : null)
  }, [dealId])

  async function handleRun() {
    if (!deal) return
    setError(null)
    setLoading(true)
    try {
      const prices = offerPrices.split(',').map((s) => s.trim()).filter(Boolean)
      const realizations = synergyRealizations.split(',').map((s) => String(Number(s.trim()) / 100))
      const r = await runScenarioSensitivity({
        base_inputs: deal.inputs,
        offer_prices: prices,
        synergy_realization_percents: realizations,
      })
      setResult(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to run sensitivity.')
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
        <h1>{deal.name} — Scenarios</h1>
        <p className="page-description">Sensitivity computed live by the backend (M4.4) — never in the browser.</p>
      </header>

      <Card title="Sweep offer price × synergy realization">
        <div className="scenario-inputs">
          <label>
            Offer prices (comma-separated)
            <input value={offerPrices} onChange={(e) => setOfferPrices(e.target.value)} />
          </label>
          <label>
            Synergy realization % (comma-separated)
            <input value={synergyRealizations} onChange={(e) => setSynergyRealizations(e.target.value)} />
          </label>
          <button className="primary-button" onClick={handleRun} disabled={loading}>
            {loading ? 'Running…' : 'Run sensitivity'}
          </button>
        </div>
        {error && <p className="error-message">{error}</p>}
      </Card>

      {result && (
        <Card title="Results">
          <table className="sensitivity-table">
            <thead>
              <tr>
                <th>Offer price</th>
                <th>Synergy realization</th>
                <th>Pro forma EPS</th>
                <th>Accretion / (dilution) %</th>
              </tr>
            </thead>
            <tbody>
              {result.cells.map((cell, i) => (
                <tr key={i}>
                  <td>${cell.offer_price_per_share}</td>
                  <td>{(Number(cell.synergy_realization_percent) * 100).toFixed(0)}%</td>
                  <td>{cell.valid ? cell.pro_forma_eps ?? <Unavailable /> : <Unavailable reason={cell.error} />}</td>
                  <td>{cell.valid && cell.eps_accretion_dilution_percent ? `${(Number(cell.eps_accretion_dilution_percent) * 100).toFixed(2)}%` : <Unavailable reason={cell.error} />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}
