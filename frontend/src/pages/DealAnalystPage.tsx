import { IntelligenceFindingsCard } from '../components/intelligence/IntelligenceFindingsCard'
import { ProviderErrorBanner } from '../components/ui/ProviderErrorBanner'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CitationList } from '../components/ui/CitationList'
import { formatCurrency, MetricGrid, MetricTile } from '../components/ui/MetricTile'
import { EmptyState, GroundingBadge, LoadingState } from '../components/ui/StateViews'
import { formatMultiple, formatPercent, formatPrice } from '../lib/financialFormat'
import { ApiError, generateDealAnalysis, generateDealAnalystForDeal } from '../lib/api'
import type { DealAnalystResult } from '../types/dealAnalyst'
import './DealAnalystPage.css'

export function DealAnalystPage() {
  const { companyId, dealId } = useParams<{ companyId?: string; dealId?: string }>()
  const isDealScoped = dealId !== undefined
  const id = Number(companyId ?? dealId)
  const backLink = isDealScoped ? `/deal-room/${id}` : `/companies/${id}`
  const memoLink = isDealScoped ? `/deal-room/${id}/memo` : `/companies/${id}/deal-analyst/memo`
  const managementCallLink = isDealScoped ? `/deal-room/${id}/management-call` : `/companies/${id}/deal-analyst/management-call`
  const icMaterialsLink = isDealScoped ? `/deal-room/${id}/ic-materials` : `/companies/${id}/deal-analyst/ic-materials`

  const [ddQuestion, setDdQuestion] = useState('')
  const [result, setResult] = useState<DealAnalystResult | null>(null)
  const providerFailed = result?.grounding_status === 'provider_error'
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleGenerate() {
    setError(null)
    setLoading(true)
    try {
      const r = isDealScoped
        ? await generateDealAnalystForDeal(id, { dd_question: ddQuestion.trim() || null })
        : await generateDealAnalysis({ company_id: id, dd_question: ddQuestion.trim() || null })
      setResult(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to generate deal analysis.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="deal-analyst-page">
      <header className="page-header">
        <Link to={backLink} className="back-link">← Back</Link>
        <h1>Deal Analyst</h1>
        <p className="page-description">
          Combines every deterministic M1–M6 calculation with M7 evidence-grounded document analysis (M8). Numbers are
          never computed by the AI layer — only narrative commentary is.
          {isDealScoped && ' Generating here saves the result to this deal.'}
        </p>
      </header>

      <Card title="Generate">
        <div className="generate-row">
          <input
            placeholder="Optional due diligence question to include…"
            value={ddQuestion}
            onChange={(e) => setDdQuestion(e.target.value)}
          />
          <button className="primary-button" onClick={handleGenerate} disabled={loading}>
            {loading ? 'Analyzing…' : 'Generate Deal Analysis'}
          </button>
        </div>
        <nav className="analyst-actions">
          <Link to={memoLink}>Generate Deal Memo</Link>
          <Link to={managementCallLink}>Generate Management Call Prep</Link>
          <Link to={icMaterialsLink}>Generate IC Materials</Link>
        </nav>
        {error && <p className="error-message">{error}</p>}
      </Card>

      {loading && <LoadingState label="Composing deal intelligence…" />}

      {result && (
        <>
          {providerFailed && <ProviderErrorBanner error={result.error} />}
          <Card title="1. Executive Deal Snapshot">
            <p>{result.key_observations || (providerFailed ? 'Not generated (AI provider error).' : '')}</p>
          </Card>
          <Card title="2. Financial Profile">
            <MetricGrid>
              <MetricTile label="Revenue growth" metric={result.intelligence.financial_metrics.revenue_growth} format={formatPercent} />
              <MetricTile label="Operating margin" metric={result.intelligence.financial_metrics.operating_margin} format={formatPercent} />
              <MetricTile label="Net margin" metric={result.intelligence.financial_metrics.net_margin} format={formatPercent} />
              <MetricTile label="ROE" metric={result.intelligence.financial_metrics.roe} format={formatPercent} />
              <MetricTile label="Free cash flow" metric={result.intelligence.financial_metrics.free_cash_flow} format={formatCurrency} />
              {result.intelligence.financial_metrics.ebitda && (
                <MetricTile label="EBITDA" metric={result.intelligence.financial_metrics.ebitda} format={formatCurrency} />
              )}
            </MetricGrid>
            <p>{result.financial_observations}</p>
          </Card>
          <Card title="3. Valuation">
            <MetricGrid>
              {result.intelligence.financial_metrics.pe_ratio && (
                <MetricTile label="P/E" metric={result.intelligence.financial_metrics.pe_ratio} format={formatMultiple} />
              )}
              {result.intelligence.financial_metrics.ev_to_revenue && (
                <MetricTile label="EV / Revenue" metric={result.intelligence.financial_metrics.ev_to_revenue} format={formatMultiple} />
              )}
              {result.intelligence.financial_metrics.ev_to_ebitda && (
                <MetricTile label="EV / EBITDA" metric={result.intelligence.financial_metrics.ev_to_ebitda} format={formatMultiple} />
              )}
              {result.intelligence.dcf?.valid && (
                <MetricTile label="DCF Enterprise Value" metric={{ value: result.intelligence.dcf.enterprise_value, reason: null }} format={formatCurrency} />
              )}
              {result.intelligence.dcf?.valid && (
                <MetricTile label="DCF Equity Value" metric={result.intelligence.dcf.equity_value} format={formatCurrency} />
              )}
            </MetricGrid>
            <p>{result.valuation_observations}</p>
          </Card>
          <Card title="4. Transaction Economics">
            {result.intelligence.deal_scenario && (
              <MetricGrid>
                <MetricTile label="Transaction value" metric={{ value: result.intelligence.deal_scenario.transaction_value, reason: null }} format={formatCurrency} />
                <MetricTile label="Pro forma EPS" metric={result.intelligence.deal_scenario.pro_forma_eps} format={formatPrice} />
                <MetricTile label="EPS accretion / (dilution)" metric={result.intelligence.deal_scenario.eps_accretion_dilution_percent} format={formatPercent} />
              </MetricGrid>
            )}
            <p>{result.transaction_observations}</p>
          </Card>
          <Card title="5. Synergies">
            {result.intelligence.synergies && (
              <MetricGrid>
                {result.intelligence.synergies.total_tax_effected_synergy_by_year.map((s, i) => (
                  <MetricTile key={i} label={`Year ${i + 1} (after-tax)`} metric={s} format={formatCurrency} />
                ))}
              </MetricGrid>
            )}
            <p>{result.synergy_observations}</p>
          </Card>
          <Card title="6. Accretion / Dilution">
            {result.intelligence.deal_scenario ? (
              <MetricGrid>
                <MetricTile label="Pro forma EPS" metric={result.intelligence.deal_scenario.pro_forma_eps} format={formatPrice} />
                <MetricTile label="EPS accretion / (dilution)" metric={result.intelligence.deal_scenario.eps_accretion_dilution_percent} format={formatPercent} />
              </MetricGrid>
            ) : (
              <EmptyState title="No transaction scenario provided" />
            )}
          </Card>
          <Card title="7. DD Findings">
            <GroundingBadge status={result.grounding_status} />
            <p>{result.dd_observations || 'No document-grounded findings for this request.'}</p>
            <CitationList citations={result.citations} />
          </Card>
          {result.reasoning_chain && result.reasoning_chain.length > 0 && (
            <Card title="Reasoning Chain">
              <ol>
                {result.reasoning_chain.map((r, i) => (
                  <li key={i}>
                    <strong>{r.step}</strong> — {r.conclusion}
                    {r.based_on_facts.length > 0 && <div><small>Based on: {r.based_on_facts.join(', ')}</small></div>}
                    <CitationList citations={r.citations} />
                  </li>
                ))}
              </ol>
            </Card>
          )}
          <IntelligenceFindingsCard findings={result.intelligence_findings} />
          <Card title="8. Key Risks">
            {result.risks.length === 0 ? <EmptyState title={providerFailed ? 'Not generated — AI provider error.' : 'No document-supported risks found.'} /> : (
              <ul>{result.risks.map((r, i) => <li key={i}>{r.title} — {r.severity}</li>)}</ul>
            )}
          </Card>
          <Card title="9. Information Gaps">
            {result.information_gaps.length === 0 ? <EmptyState title={providerFailed ? 'Not generated — AI provider error.' : 'No information gaps.'} /> : (
              <ul>{result.information_gaps.map((g, i) => <li key={i}>{g.question}</li>)}</ul>
            )}
          </Card>
          <Card title="10. Management Questions">
            {result.follow_up_questions.length === 0 ? <EmptyState title={providerFailed ? 'Not generated — AI provider error.' : 'No follow-up questions generated.'} /> : (
              <ul>{result.follow_up_questions.map((q, i) => <li key={i}>{q.question}</li>)}</ul>
            )}
          </Card>
          <Card title="11. Evidence">
            <CitationList citations={result.citations} />
          </Card>
        </>
      )}

      {!loading && !result && !error && <EmptyState title="No analysis yet" description="Click Generate Deal Analysis to see results." />}
    </div>
  )
}
