import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CitationList } from '../components/ui/CitationList'
import { IntelligenceFindingsCard } from '../components/intelligence/IntelligenceFindingsCard'
import { ProviderErrorBanner } from '../components/ui/ProviderErrorBanner'
import { formatCurrency, MetricGrid, MetricTile } from '../components/ui/MetricTile'
import { EmptyState, GroundingBadge, LoadingState, SuccessToast } from '../components/ui/StateViews'
import { formatMultiple, formatPercent } from '../lib/financialFormat'
import { ApiError, generateDealMemo, generateDealMemoForDeal } from '../lib/api'
import type { DealMemoResult } from '../types/dealAnalyst'
import './DealMemoPage.css'

const SECTIONS: [string, keyof DealMemoResult][] = [
  ['1. Transaction Overview', 'transaction_overview'],
  ['2. Target Overview', 'target_overview'],
  ['3. Financial Profile', 'financial_profile'],
  ['4. Valuation', 'valuation'],
  ['5. Transaction Structure', 'transaction_structure'],
  ['6. Synergies', 'synergies'],
  ['7. Accretion / Dilution', 'accretion_dilution'],
  ['8. DD Findings', 'dd_findings'],
]

export function DealMemoPage() {
  const { companyId, dealId } = useParams<{ companyId?: string; dealId?: string }>()
  const isDealScoped = dealId !== undefined
  const id = Number(companyId ?? dealId)
  const backLink = isDealScoped ? `/deal-room/${id}/deal-analyst` : `/companies/${id}/deal-analyst`
  const [memo, setMemo] = useState<DealMemoResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  async function handleGenerate() {
    setError(null)
    setLoading(true)
    try {
      setMemo(isDealScoped ? await generateDealMemoForDeal(id) : await generateDealMemo({ company_id: id }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to generate deal memo.')
    } finally {
      setLoading(false)
    }
  }

  function copySection(text: string) {
    navigator.clipboard?.writeText(text).then(() => {
      setToast('Copied to clipboard.')
      setTimeout(() => setToast(null), 2000)
    })
  }

  return (
    <div className="deal-memo-page">
      <header className="page-header no-print">
        <Link to={backLink} className="back-link">← Deal Analyst</Link>
        <h1>Deal Memo</h1>
        <div className="memo-actions">
          <button className="primary-button" onClick={handleGenerate} disabled={loading}>
            {loading ? 'Generating…' : memo ? 'Regenerate' : 'Generate Deal Memo'}
          </button>
          {memo && <button onClick={() => window.print()}>Print-friendly view</button>}
        </div>
        {error && <p className="error-message">{error}</p>}
      </header>

      {toast && <SuccessToast message={toast} />}

      {loading && <LoadingState label="Drafting memo…" />}

      {!loading && !memo && <EmptyState title="No memo yet" description="Click Generate Deal Memo above." />}

      {memo && memo.grounding_status === 'provider_error' && <ProviderErrorBanner error={memo.error} />}

      {memo && (
        <div className="memo-body">
          {SECTIONS.map(([title, key]) => (
            <Card key={key} title={title} actions={<button className="copy-button no-print" onClick={() => copySection(String(memo[key]))}>Copy</button>}>
              {key === 'financial_profile' && (
                <MetricGrid>
                  <MetricTile label="Revenue growth" metric={memo.intelligence.financial_metrics.revenue_growth} format={formatPercent} />
                  <MetricTile label="Operating margin" metric={memo.intelligence.financial_metrics.operating_margin} format={formatPercent} />
                  <MetricTile label="Net margin" metric={memo.intelligence.financial_metrics.net_margin} format={formatPercent} />
                  <MetricTile label="Free cash flow" metric={memo.intelligence.financial_metrics.free_cash_flow} format={formatCurrency} />
                </MetricGrid>
              )}
              {key === 'valuation' && (
                <MetricGrid>
                  {memo.intelligence.financial_metrics.pe_ratio && (
                    <MetricTile label="P/E" metric={memo.intelligence.financial_metrics.pe_ratio} format={formatMultiple} />
                  )}
                  {memo.intelligence.financial_metrics.ev_to_ebitda && (
                    <MetricTile label="EV / EBITDA" metric={memo.intelligence.financial_metrics.ev_to_ebitda} format={formatMultiple} />
                  )}
                  {memo.intelligence.dcf?.valid && (
                    <MetricTile label="DCF Enterprise Value" metric={{ value: memo.intelligence.dcf.enterprise_value, reason: null }} format={formatCurrency} />
                  )}
                </MetricGrid>
              )}
              <p>{String(memo[key]) || <EmptyState title="Unavailable for this deal" />}</p>
              {key === 'dd_findings' && <GroundingBadge status={memo.grounding_status} />}
            </Card>
          ))}
          <IntelligenceFindingsCard findings={memo.intelligence_findings} />
          <Card title="9. Key Risks">
            {memo.key_risks.length === 0 ? <EmptyState title="No document-supported risks." /> : (
              <ul>{memo.key_risks.map((r, i) => <li key={i}>{r.title} — {r.severity}</li>)}</ul>
            )}
          </Card>
          <Card title="10. Information Gaps">
            {memo.information_gaps.length === 0 ? <EmptyState title="No information gaps." /> : (
              <ul>{memo.information_gaps.map((g, i) => <li key={i}>{g.question}</li>)}</ul>
            )}
          </Card>
          <Card title="11. Key Questions">
            {memo.key_questions.length === 0 ? <EmptyState title="No follow-up questions." /> : (
              <ul>{memo.key_questions.map((q, i) => <li key={i}>{q.question}</li>)}</ul>
            )}
          </Card>
          <Card title="12. Supporting Evidence">
            <CitationList citations={memo.citations} />
          </Card>
          <Card title="13. Methodology / Assumptions">
            <ul>{memo.methodology_assumptions.map((m, i) => <li key={i}>{m}</li>)}</ul>
          </Card>
        </div>
      )}
    </div>
  )
}
