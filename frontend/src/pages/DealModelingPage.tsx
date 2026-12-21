import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, createDealScenario } from '../lib/api'
import { createDeal } from '../lib/dealStore'
import { formatCurrencyCompact as formatCurrency } from '../lib/financialFormat'
import type { DealScenarioInput, DealScenarioResult } from '../types/dealScenario'
import './DealModelingPage.css'

interface FormState {
  buyer_company_id: string
  target_company_id: string
  offer_price_per_share: string
  target_shares_outstanding: string
  buyer_shares_outstanding: string
  acquirer_share_price: string
  cash_consideration_percent: string
  transaction_fees_percent: string
  financing_amount: string
  interest_rate: string
  tax_rate: string
  synergy_amount: string
  synergy_realization_percent: string
}

const DEFAULT_FORM: FormState = {
  buyer_company_id: '',
  target_company_id: '',
  offer_price_per_share: '',
  target_shares_outstanding: '',
  buyer_shares_outstanding: '',
  acquirer_share_price: '',
  cash_consideration_percent: '100',
  transaction_fees_percent: '2',
  financing_amount: '0',
  interest_rate: '0',
  tax_rate: '25',
  synergy_amount: '0',
  synergy_realization_percent: '100',
}

function formatMetric(value: string | null, reason: string | null): string {
  if (value === null) return `Unavailable${reason ? ` — ${reason}` : ''}`
  return formatCurrency(value)
}

export function DealModelingPage() {
  const navigate = useNavigate()
  const [form, setForm] = useState<FormState>(DEFAULT_FORM)
  const [result, setResult] = useState<DealScenarioResult | null>(null)
  const [lastPayload, setLastPayload] = useState<DealScenarioInput | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [dealName, setDealName] = useState('')

  function update(patch: Partial<FormState>) {
    setForm((prev) => ({ ...prev, ...patch }))
  }

  function handleSaveDeal() {
    if (!lastPayload || !result) return
    const name = dealName.trim() || `Deal ${lastPayload.buyer_company_id} → ${lastPayload.target_company_id}`
    const deal = createDeal(name, lastPayload, result)
    navigate(`/deals/${deal.id}/scenarios`)
  }

  const cashPercent = Number(form.cash_consideration_percent || '0')
  const stockPercent = 100 - cashPercent

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    const buyerId = Number.parseInt(form.buyer_company_id, 10)
    const targetId = Number.parseInt(form.target_company_id, 10)
    if (!Number.isFinite(buyerId) || !Number.isFinite(targetId)) {
      setError('Buyer and target company IDs are required (see the Company Intelligence page for IDs).')
      return
    }

    const payload: DealScenarioInput = {
      buyer_company_id: buyerId,
      target_company_id: targetId,
      offer_price_per_share: form.offer_price_per_share,
      target_shares_outstanding: form.target_shares_outstanding,
      buyer_shares_outstanding: form.buyer_shares_outstanding,
      acquirer_share_price: form.acquirer_share_price.trim() === '' ? null : form.acquirer_share_price,
      cash_consideration_percent: String(cashPercent / 100),
      stock_consideration_percent: String(stockPercent / 100),
      transaction_fees_percent: String(Number(form.transaction_fees_percent || '0') / 100),
      financing_amount: form.financing_amount || '0',
      interest_rate: String(Number(form.interest_rate || '0') / 100),
      tax_rate: String(Number(form.tax_rate || '0') / 100),
      synergy_amount: form.synergy_amount || '0',
      synergy_realization_percent: String(Number(form.synergy_realization_percent || '0') / 100),
    }

    setLoading(true)
    try {
      const response = await createDealScenario(payload)
      setResult(response)
      setLastPayload(payload)
    } catch (err) {
      setResult(null)
      setError(err instanceof ApiError ? `${err.message}` : 'Failed to build deal scenario.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="deal-modeling-page">
      <header className="page-header">
        <Link to="/dashboard" className="back-link">
          ← Back
        </Link>
        <h1>Deal Modeling</h1>
        <p className="page-description">
          Builds a deal model, pro forma P&amp;L, and accretion/dilution analysis (M4.1–M4.4) for a
          buyer/target pair already in the company universe. Figures that can't be computed from
          available financial data are shown as unavailable, never fabricated as zero.
        </p>
      </header>

      <form className="deal-form" onSubmit={handleSubmit}>
        <div className="deal-form-grid">
          <label>
            Buyer company ID
            <input
              type="number"
              value={form.buyer_company_id}
              onChange={(e) => update({ buyer_company_id: e.target.value })}
              required
            />
          </label>
          <label>
            Target company ID
            <input
              type="number"
              value={form.target_company_id}
              onChange={(e) => update({ target_company_id: e.target.value })}
              required
            />
          </label>
          <label>
            Offer price per share ($)
            <input
              type="number"
              value={form.offer_price_per_share}
              onChange={(e) => update({ offer_price_per_share: e.target.value })}
              required
            />
          </label>
          <label>
            Target shares outstanding
            <input
              type="number"
              value={form.target_shares_outstanding}
              onChange={(e) => update({ target_shares_outstanding: e.target.value })}
              required
            />
          </label>
          <label>
            Buyer shares outstanding
            <input
              type="number"
              value={form.buyer_shares_outstanding}
              onChange={(e) => update({ buyer_shares_outstanding: e.target.value })}
              required
            />
          </label>
          <label>
            Acquirer share price ($, required for stock consideration)
            <input
              type="number"
              value={form.acquirer_share_price}
              onChange={(e) => update({ acquirer_share_price: e.target.value })}
            />
          </label>
          <label>
            Cash consideration % ({cashPercent}% cash / {stockPercent}% stock)
            <input
              type="range"
              min={0}
              max={100}
              value={form.cash_consideration_percent}
              onChange={(e) => update({ cash_consideration_percent: e.target.value })}
            />
          </label>
          <label>
            Transaction fees %
            <input
              type="number"
              value={form.transaction_fees_percent}
              onChange={(e) => update({ transaction_fees_percent: e.target.value })}
            />
          </label>
          <label>
            Financing amount ($)
            <input
              type="number"
              value={form.financing_amount}
              onChange={(e) => update({ financing_amount: e.target.value })}
            />
          </label>
          <label>
            Interest rate %
            <input
              type="number"
              value={form.interest_rate}
              onChange={(e) => update({ interest_rate: e.target.value })}
            />
          </label>
          <label>
            Tax rate %
            <input type="number" value={form.tax_rate} onChange={(e) => update({ tax_rate: e.target.value })} />
          </label>
          <label>
            Synergy amount ($)
            <input
              type="number"
              value={form.synergy_amount}
              onChange={(e) => update({ synergy_amount: e.target.value })}
            />
          </label>
          <label>
            Synergy realization %
            <input
              type="number"
              value={form.synergy_realization_percent}
              onChange={(e) => update({ synergy_realization_percent: e.target.value })}
            />
          </label>
        </div>

        <button type="submit" disabled={loading} className="primary-button">
          {loading ? 'Building…' : 'Build scenario'}
        </button>

        {error && <p className="error-message">{error}</p>}
      </form>

      {result && (
        <section className="deal-results">
          <div className="save-deal-row">
            <input
              type="text"
              placeholder="Name this deal (optional)"
              value={dealName}
              onChange={(e) => setDealName(e.target.value)}
            />
            <button type="button" className="primary-button" onClick={handleSaveDeal}>
              Save deal → Scenarios & Synergies
            </button>
          </div>
          <h2>Transaction</h2>
          <dl className="metric-grid">
            <div>
              <dt>Equity purchase price</dt>
              <dd>{formatCurrency(result.deal.equity_purchase_price)}</dd>
            </div>
            <div>
              <dt>Transaction fees</dt>
              <dd>{formatCurrency(result.deal.transaction_fees)}</dd>
            </div>
            <div>
              <dt>Transaction value</dt>
              <dd>{formatCurrency(result.transaction_value)}</dd>
            </div>
            <div>
              <dt>Implied enterprise value</dt>
              <dd>{formatMetric(result.deal.implied_enterprise_value.value, result.deal.implied_enterprise_value.reason)}</dd>
            </div>
            <div>
              <dt>Cash consideration</dt>
              <dd>{formatCurrency(result.deal.cash_consideration_amount)}</dd>
            </div>
            <div>
              <dt>Stock consideration</dt>
              <dd>{formatCurrency(result.deal.stock_consideration_amount)}</dd>
            </div>
          </dl>

          <h2>Synergies &amp; financing</h2>
          <dl className="metric-grid">
            <div>
              <dt>Realized synergies (after tax)</dt>
              <dd>{formatCurrency(result.realized_synergies_after_tax)}</dd>
            </div>
            <div>
              <dt>Financing interest expense (after tax)</dt>
              <dd>{formatCurrency(result.financing_interest_expense_after_tax)}</dd>
            </div>
          </dl>

          <h2>Pro forma &amp; accretion/dilution</h2>
          <dl className="metric-grid">
            <div>
              <dt>Pro forma net income</dt>
              <dd>{formatMetric(result.pro_forma_net_income.value, result.pro_forma_net_income.reason)}</dd>
            </div>
            <div>
              <dt>Buyer EPS</dt>
              <dd>{formatMetric(result.accretion_dilution.buyer_eps.value, result.accretion_dilution.buyer_eps.reason)}</dd>
            </div>
            <div>
              <dt>New shares issued</dt>
              <dd>
                {formatMetric(
                  result.accretion_dilution.new_shares_issued.value,
                  result.accretion_dilution.new_shares_issued.reason,
                )}
              </dd>
            </div>
            <div>
              <dt>Pro forma EPS</dt>
              <dd>{formatMetric(result.pro_forma_eps.value, result.pro_forma_eps.reason)}</dd>
            </div>
            <div>
              <dt>EPS accretion / (dilution) %</dt>
              <dd>
                {result.eps_accretion_dilution_percent.value === null
                  ? `Unavailable — ${result.eps_accretion_dilution_percent.reason}`
                  : `${(Number(result.eps_accretion_dilution_percent.value) * 100).toFixed(2)}%`}
              </dd>
            </div>
          </dl>
        </section>
      )}
    </div>
  )
}
