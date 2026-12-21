import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CompanySearchSelect, resolveCompanyById } from '../components/CompanySearchSelect'
import { ApiError, createDeal } from '../lib/api'
import type { Company } from '../types/company'
import type { DealType } from '../types/dealWorkspace'
import './CreateDealPage.css'

const DEAL_TYPES: { value: DealType; label: string }[] = [
  { value: 'buy_side', label: 'Buy-side' },
  { value: 'sell_side', label: 'Sell-side' },
  { value: 'merger_of_equals', label: 'Merger of equals' },
  { value: 'other', label: 'Other' },
]

export function CreateDealPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const prefilledTargetId = searchParams.get('targetCompanyId')

  const [target, setTarget] = useState<Company | null>(null)
  const [buyer, setBuyer] = useState<Company | null>(null)
  const [name, setName] = useState('')
  const [dealType, setDealType] = useState<DealType>('buy_side')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (prefilledTargetId) {
      resolveCompanyById(Number(prefilledTargetId)).then((company) => {
        if (company) setTarget(company)
      })
    }
  }, [prefilledTargetId])

  useEffect(() => {
    if (target && !name) {
      setName(`Acquisition of ${target.legal_name}`)
    }
  }, [target]) // eslint-disable-line react-hooks/exhaustive-deps

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    if (!buyer || !target) {
      setError('Select both a buyer and a target company.')
      return
    }
    if (buyer.id === target.id) {
      setError('Buyer and target must be different companies.')
      return
    }
    if (!name.trim()) {
      setError('Deal name is required.')
      return
    }

    setSubmitting(true)
    try {
      const deal = await createDeal({
        name: name.trim(),
        deal_type: dealType,
        buyer_company_id: buyer.id,
        target_company_id: target.id,
        description: description.trim() || null,
      })
      navigate(`/deal-room/${deal.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to create deal.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="create-deal-page">
      <header className="page-header">
        <Link to="/deal-room" className="back-link">← Deal Room</Link>
        <h1>Create Deal</h1>
        <p className="page-description">
          Creates a persistent deal record connecting a buyer and target. Scenarios, documents, due diligence, and AI
          outputs generated afterward are all saved to this deal.
        </p>
      </header>

      <Card title="Deal Details">
        <form onSubmit={handleSubmit} className="create-deal-form">
          <label>
            Deal name
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Acquisition of Target Co." />
          </label>

          <label>
            Deal type
            <select value={dealType} onChange={(e) => setDealType(e.target.value as DealType)}>
              {DEAL_TYPES.map((t) => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
          </label>

          <CompanySearchSelect label="Buyer company" value={buyer} onChange={setBuyer} excludeCompanyId={target?.id} />
          <CompanySearchSelect label="Target company" value={target} onChange={setTarget} excludeCompanyId={buyer?.id} />

          <label>
            Description (optional)
            <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} />
          </label>

          {error && <p className="error-message">{error}</p>}

          <button type="submit" className="primary-button" disabled={submitting}>
            {submitting ? 'Creating…' : 'Create Deal'}
          </button>
        </form>
      </Card>
    </div>
  )
}
