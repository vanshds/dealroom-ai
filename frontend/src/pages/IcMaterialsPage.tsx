import { IntelligenceFindingsCard } from '../components/intelligence/IntelligenceFindingsCard'
import { ProviderErrorBanner } from '../components/ui/ProviderErrorBanner'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CitationList } from '../components/ui/CitationList'
import { formatCurrency, MetricGrid, MetricTile } from '../components/ui/MetricTile'
import { EmptyState, GroundingBadge, LoadingState } from '../components/ui/StateViews'
import { formatMultiple, formatPercent } from '../lib/financialFormat'
import { ApiError, generateIcMaterials, generateIcMaterialsForDeal } from '../lib/api'
import type { ICMaterialResult } from '../types/dealAnalyst'
import './IcMaterialsPage.css'

const SECTIONS: [string, keyof ICMaterialResult][] = [
  ['Transaction Summary', 'transaction_summary'],
  ['Strategic Rationale', 'strategic_rationale'],
  ['Financial Profile', 'financial_profile'],
  ['Valuation', 'valuation'],
  ['Transaction Economics', 'transaction_economics'],
  ['Synergy Case', 'synergy_case'],
  ['Accretion / Dilution', 'accretion_dilution'],
  ['DD Findings', 'dd_findings'],
]

export function IcMaterialsPage() {
  const { companyId, dealId } = useParams<{ companyId?: string; dealId?: string }>()
  const isDealScoped = dealId !== undefined
  const id = Number(companyId ?? dealId)
  const backLink = isDealScoped ? `/deal-room/${id}/deal-analyst` : `/companies/${id}/deal-analyst`
  const [result, setResult] = useState<ICMaterialResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleGenerate() {
    setError(null)
    setLoading(true)
    try {
      setResult(isDealScoped ? await generateIcMaterialsForDeal(id) : await generateIcMaterials({ company_id: id }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to generate IC materials.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="ic-materials-page">
      <header className="page-header">
        <Link to={backLink} className="back-link">← Deal Analyst</Link>
        <h1>IC Materials</h1>
        <p className="page-description">Structured Investment Committee sections (M8.5). PowerPoint export is not implemented yet.</p>
        <button className="primary-button" onClick={handleGenerate} disabled={loading}>
          {loading ? 'Generating…' : result ? 'Regenerate' : 'Generate IC Materials'}
        </button>
        {error && <p className="error-message">{error}</p>}
      </header>

      {loading && <LoadingState label="Preparing IC materials…" />}
      {!loading && !result && <EmptyState title="No materials yet" description="Click Generate above." />}

      {result && result.grounding_status === 'provider_error' && <ProviderErrorBanner error={result.error} />}

      {result && (
        <>
          {SECTIONS.map(([title, key]) => (
            <Card key={key} title={title}>
              {key === 'financial_profile' && (
                <MetricGrid>
                  <MetricTile label="Revenue growth" metric={result.intelligence.financial_metrics.revenue_growth} format={formatPercent} />
                  <MetricTile label="Operating margin" metric={result.intelligence.financial_metrics.operating_margin} format={formatPercent} />
                  <MetricTile label="Free cash flow" metric={result.intelligence.financial_metrics.free_cash_flow} format={formatCurrency} />
                </MetricGrid>
              )}
              {key === 'valuation' && (
                <MetricGrid>
                  {result.intelligence.financial_metrics.pe_ratio && (
                    <MetricTile label="P/E" metric={result.intelligence.financial_metrics.pe_ratio} format={formatMultiple} />
                  )}
                  {result.intelligence.dcf?.valid && (
                    <MetricTile label="DCF Enterprise Value" metric={{ value: result.intelligence.dcf.enterprise_value, reason: null }} format={formatCurrency} />
                  )}
                </MetricGrid>
              )}
              <p>{String(result[key]) || <EmptyState title="Unavailable for this deal" />}</p>
              {key === 'dd_findings' && <GroundingBadge status={result.grounding_status} />}
            </Card>
          ))}
          <IntelligenceFindingsCard findings={result.intelligence_findings} />
          <Card title="Key Risks">
            {result.key_risks.length === 0 ? <EmptyState title="No document-supported risks." /> : (
              <ul>{result.key_risks.map((r, i) => <li key={i}>{r.title} — {r.severity}</li>)}</ul>
            )}
          </Card>
          <Card title="Information Gaps">
            {result.information_gaps.length === 0 ? <EmptyState title="No information gaps." /> : (
              <ul>{result.information_gaps.map((g, i) => <li key={i}>{g.question}</li>)}</ul>
            )}
          </Card>
          <Card title="Diligence Questions">
            {result.diligence_questions.length === 0 ? <EmptyState title="No diligence questions." /> : (
              <ul>{result.diligence_questions.map((q, i) => <li key={i}>{q.question}</li>)}</ul>
            )}
          </Card>
          <Card title="Assumptions">
            <ul>{result.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </Card>
          <Card title="Supporting citations">
            <CitationList citations={result.citations} />
          </Card>
        </>
      )}
    </div>
  )
}
