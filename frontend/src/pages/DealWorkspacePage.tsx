import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { formatCurrency, MetricGrid, MetricTile } from '../components/ui/MetricTile'
import { formatDateTime, formatPercent, formatPrice } from '../lib/financialFormat'
import { EmptyState, ErrorState, GroundingBadge, LoadingState, Unavailable } from '../components/ui/StateViews'
import { getMarketSnapshot } from '../lib/api/marketData'
import { Tabs, type TabItem } from '../components/ui/Tabs'
import {
  ApiError,
  backfillMarketSnapshot,
  createDealScenarioRecord,
  generateDealRiskExtraction,
  getCompanyFinancials,
  getDealOverview,
  getSavedDealRiskExtraction,
  linkDocumentToDeal,
  listDealScenarios,
  listDocuments,
  unlinkDocumentFromDeal,
} from '../lib/api'
import { LineTrendChart } from '../components/ui/charts/LineTrendChart'
import { CitationList } from '../components/ui/CitationList'
import { InvestigationTab } from '../components/intelligence/InvestigationTab'
import { DealTruthTab } from '../components/intelligence/DealTruthTab'
import { MeetingsTab } from '../components/intelligence/MeetingsTab'
import { StressTab } from '../components/intelligence/StressTab'
import { MemoryTab } from '../components/intelligence/MemoryTab'
import { IntelligenceSummary } from '../components/intelligence/IntelligenceSummary'
import type { DealDocument } from '../types/documents'
import type { Risk } from '../types/dueDiligence'
import type { DealOverview, DealScenarioRecord } from '../types/dealWorkspace'
import './DealWorkspacePage.css'

function RevenueTrendCard({ companyId, companyName }: { companyId: number; companyName: string }) {
  const [points, setPoints] = useState<{ label: string; value: number | null }[] | null>(null)

  useEffect(() => {
    getCompanyFinancials(companyId)
      .then((r) => {
        const annual = r.periods
          .filter((p) => p.period_type === 'annual')
          .sort((a, b) => a.fiscal_year - b.fiscal_year)
          .slice(-6)
        setPoints(
          annual.map((p) => {
            const revenueItem = p.statements.flatMap((s) => s.line_items).find((li) => li.code === 'revenue')
            return { label: String(p.fiscal_year), value: revenueItem ? Number(revenueItem.value) : null }
          })
        )
      })
      .catch(() => setPoints([]))
  }, [companyId])

  if (points === null) return null // loading - don't block the rest of the overview on this one chart
  if (points.filter((p) => p.value !== null).length < 2) return null // not enough data to chart, say nothing rather than an empty box

  return (
    <Card title={`${companyName} — Revenue Trend`}>
      <LineTrendChart points={points} />
    </Card>
  )
}

function BackfillMarketDataButton({ companyId, onDone }: { companyId: number; onDone: () => void }) {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleClick() {
    setError(null)
    setLoading(true)
    try {
      await backfillMarketSnapshot(companyId)
      onDone()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Backfill failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="backfill-action">
      <button onClick={handleClick} disabled={loading}>
        {loading ? 'Fetching…' : 'Fetch quote from Finnhub'}
      </button>
      {error && <span className="error-message">{error}</span>}
    </div>
  )
}

function OverviewTab({ overview, dealId, onChanged }: { overview: DealOverview; dealId: number; onChanged: () => void }) {
  return (
    <div className="workspace-overview">
      <Card title="Transaction">
        <MetricGrid>
          <MetricTile label="Offer price / share" metric={overview.offer_price_per_share ?? { value: null, reason: 'No scenario saved yet.' }} format={formatPrice} />
          <MetricTile label="Transaction value" metric={overview.transaction_value ?? { value: null, reason: 'No scenario saved yet.' }} format={formatCurrency} />
          <MetricTile label="Pro forma EPS" metric={overview.pro_forma_eps ?? { value: null, reason: 'No scenario saved yet.' }} format={formatPrice} />
          <MetricTile label="EPS accretion / (dilution)" metric={overview.eps_accretion_dilution_percent ?? { value: null, reason: 'No scenario saved yet.' }} format={formatPercent} />
          <MetricTile label="Realized synergies (after tax)" metric={overview.realized_synergies_after_tax ?? { value: null, reason: 'No scenario saved yet.' }} format={formatCurrency} />
        </MetricGrid>
        {overview.active_scenario_name && <p className="scenario-note">From saved scenario: <strong>{overview.active_scenario_name}</strong></p>}
      </Card>

      <Card title="Target Standalone Valuation">
        <MetricGrid>
          <MetricTile label="Market cap" metric={overview.target_market_cap ?? { value: null, reason: 'Unavailable' }} format={formatCurrency} />
          <MetricTile label="Enterprise value" metric={overview.target_enterprise_value ?? { value: null, reason: 'Unavailable' }} format={formatCurrency} />
        </MetricGrid>
        {overview.target_market_cap?.value == null && (
          <BackfillMarketDataButton companyId={overview.target_company.id} onDone={onChanged} />
        )}
      </Card>

      <RevenueTrendCard companyId={overview.target_company.id} companyName={overview.target_company.legal_name} />

      <Card title="Due Diligence & Documents">
        <ul className="overview-fact-list">
          <li>Documents linked to this deal: <strong>{overview.document_count}</strong></li>
          <li>
            DD risks identified:{' '}
            <strong>
              {overview.dd_risk_count !== null ? (
                overview.dd_risk_count
              ) : overview.dd_risk_extraction.grounding_status === 'provider_error' ? (
                <Unavailable reason="AI provider unavailable when risk extraction last ran — retry from the Due Diligence & Risks tab." />
              ) : (
                <Unavailable reason="Risk extraction not yet run for this deal." />
              )}
            </strong>
          </li>
        </ul>
      </Card>

      <IntelligenceSummary knowledge={overview.intelligence} />

      <Card title="AI Deliverables">
        <ul className="artifact-status-list">
          {(
            [
              ['Deal Analyst', overview.deal_analyst, `/deal-room/${dealId}/deal-analyst`],
              ['Deal Memo', overview.deal_memo, `/deal-room/${dealId}/memo`],
              ['Management Call', overview.management_call, `/deal-room/${dealId}/management-call`],
              ['IC Materials', overview.ic_materials, `/deal-room/${dealId}/ic-materials`],
            ] as const
          ).map(([label, status, link]) => (
            <li key={label}>
              <Link to={link}>{label}</Link>
              {status.generated ? (
                <>
                  {' — generated '}
                  {status.created_at && formatDateTime(status.created_at)}
                  {status.grounding_status && <GroundingBadge status={status.grounding_status} />}
                </>
              ) : (
                <span className="not-generated"> — not generated yet</span>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}

function ScenarioTab({
  dealId,
  targetId,
  buyerId,
  onChanged,
}: {
  dealId: number
  targetId: number
  buyerId: number
  onChanged: () => void
}) {
  const [scenarios, setScenarios] = useState<DealScenarioRecord[] | null>(null)
  const [name, setName] = useState('Base Case')
  const [offerPrice, setOfferPrice] = useState('')
  const [targetShares, setTargetShares] = useState('')
  const [buyerShares, setBuyerShares] = useState('')
  const [cashPercent, setCashPercent] = useState('1')
  const [synergyAmount, setSynergyAmount] = useState('0')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  function refresh() {
    listDealScenarios(dealId).then((r) => setScenarios(r.items)).catch(() => setScenarios([]))
  }

  useEffect(refresh, [dealId])

  const [targetPrice, setTargetPrice] = useState<string | null>(null)
  // Prefill share counts from ingested market data so a scenario is never
  // built on hand-typed guesses; the user can still override every field.
  useEffect(() => {
    getMarketSnapshot(targetId)
      .then((s) => {
        if (!s) return
        if (s.shares_outstanding) setTargetShares((cur) => cur || String(Math.round(Number(s.shares_outstanding))))
        if (s.share_price) setTargetPrice(s.share_price)
      })
      .catch(() => undefined)
    getMarketSnapshot(buyerId)
      .then((s) => {
        if (s?.shares_outstanding) setBuyerShares((cur) => cur || String(Math.round(Number(s.shares_outstanding))))
      })
      .catch(() => undefined)
  }, [targetId, buyerId])

  async function handleSave() {
    setError(null)
    const stockPercent = String(1 - Number(cashPercent || '0'))
    if (!offerPrice || !targetShares || !buyerShares) {
      setError('Offer price, target shares outstanding, and buyer shares outstanding are required.')
      return
    }
    setSaving(true)
    try {
      await createDealScenarioRecord(dealId, {
        name,
        inputs: {
          buyer_company_id: buyerId,
          target_company_id: targetId,
          offer_price_per_share: offerPrice,
          target_shares_outstanding: targetShares,
          buyer_shares_outstanding: buyerShares,
          cash_consideration_percent: cashPercent,
          stock_consideration_percent: stockPercent,
          synergy_amount: synergyAmount,
        },
      })
      refresh()
      onChanged()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to save scenario.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="workspace-scenario">
      <Card title="Save a scenario">
        <div className="scenario-form">
          <label>Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label>Offer price / share<input value={offerPrice} onChange={(e) => setOfferPrice(e.target.value)} placeholder={targetPrice ? `current price ${formatPrice(targetPrice)}` : 'e.g. 50'} /></label>
          <label>Target shares outstanding<input value={targetShares} onChange={(e) => setTargetShares(e.target.value)} /></label>
          <label>Buyer shares outstanding<input value={buyerShares} onChange={(e) => setBuyerShares(e.target.value)} /></label>
          <label>Cash consideration % (0-1)<input value={cashPercent} onChange={(e) => setCashPercent(e.target.value)} /></label>
          <label>Annual synergy amount<input value={synergyAmount} onChange={(e) => setSynergyAmount(e.target.value)} /></label>
        </div>
        {error && <p className="error-message">{error}</p>}
        <button className="primary-button" onClick={handleSave} disabled={saving}>
          {saving ? 'Saving…' : 'Save & Calculate'}
        </button>
      </Card>

      {scenarios === null && <LoadingState label="Loading scenarios…" />}
      {scenarios !== null && scenarios.length === 0 && <EmptyState title="No scenarios saved yet" />}
      {scenarios !== null &&
        scenarios.map((s) => (
          <Card key={s.id} title={s.name}>
            <MetricGrid>
              <MetricTile label="Transaction value" metric={{ value: s.results.transaction_value, reason: null }} format={formatCurrency} />
              <MetricTile label="Pro forma EPS" metric={s.results.pro_forma_eps} format={formatPrice} />
              <MetricTile label="EPS accretion / (dilution)" metric={s.results.eps_accretion_dilution_percent} format={formatPercent} />
            </MetricGrid>
          </Card>
        ))}
    </div>
  )
}

function DocumentsTab({
  dealId,
  targetId,
  buyerId,
  onChanged,
}: {
  dealId: number
  targetId: number
  buyerId: number
  onChanged: () => void
}) {
  const [dealDocs, setDealDocs] = useState<DealDocument[] | null>(null)
  const [candidateDocs, setCandidateDocs] = useState<DealDocument[]>([])

  function refresh() {
    listDocuments({ deal_id: dealId, page_size: 100 }).then((r) => setDealDocs(r.items))
    Promise.all([
      listDocuments({ company_id: targetId, page_size: 100 }),
      listDocuments({ company_id: buyerId, page_size: 100 }),
    ]).then(([t, b]) => setCandidateDocs([...t.items, ...b.items]))
  }

  useEffect(refresh, [dealId, targetId, buyerId])

  const linkedIds = new Set((dealDocs ?? []).map((d) => d.id))
  const unlinked = candidateDocs.filter((d) => !linkedIds.has(d.id))

  function handleUnlink(documentId: number) {
    unlinkDocumentFromDeal(documentId).then(() => {
      refresh()
      onChanged()
    })
  }

  function handleLink(documentId: number) {
    linkDocumentToDeal(documentId, dealId).then(() => {
      refresh()
      onChanged()
    })
  }

  return (
    <div className="workspace-documents">
      <Card title="Linked to this deal">
        {dealDocs === null && <LoadingState label="Loading documents…" />}
        {dealDocs !== null && dealDocs.length === 0 && <EmptyState title="No documents linked yet" />}
        {dealDocs !== null && dealDocs.length > 0 && (
          <ul className="document-list">
            {dealDocs.map((d) => (
              <li key={d.id}>
                <Link to={`/companies/${d.company_id}/documents/${d.id}`}>{d.title}</Link>
                <span className={`doc-status doc-status-${d.status}`}>{d.status}</span>
                <button onClick={() => handleUnlink(d.id)}>Unlink</button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Buyer / target documents available to link">
        {unlinked.length === 0 ? (
          <EmptyState title="No unlinked documents" description="Upload documents from the company's Documents page first." />
        ) : (
          <ul className="document-list">
            {unlinked.map((d) => (
              <li key={d.id}>
                <span>{d.title} ({d.company_id === targetId ? 'target' : 'buyer'})</span>
                <button onClick={() => handleLink(d.id)}>Link to deal</button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

const PROVIDER_ERROR_MESSAGES: Record<string, string> = {
  provider_error: 'AI provider unavailable — the last attempt failed (rate limit, timeout, or provider outage). Retry below.',
}

function RisksTab({ dealId, targetId, onChanged }: { dealId: number; targetId: number; onChanged: () => void }) {
  // `risks: []` means two very different things depending on `groundingStatus`
  // - a real zero-risk finding (success) vs. an empty result because the AI
  // provider failed - these must never be shown as the same thing (Part 9).
  const [risks, setRisks] = useState<Risk[] | null>(null)
  const [groundingStatus, setGroundingStatus] = useState<string | null>(null)
  const [providerError, setProviderError] = useState<string | null>(null)
  const [hasRunBefore, setHasRunBefore] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getSavedDealRiskExtraction(dealId)
      .then((artifact) => {
        if (!artifact) return
        setHasRunBefore(true)
        setGroundingStatus(artifact.grounding_status)
        const content = artifact.content as { risks: Risk[]; error?: string | null }
        setProviderError(artifact.grounding_status === 'provider_error' ? content.error ?? null : null)
        setRisks(artifact.grounding_status === 'provider_error' ? null : content.risks ?? null)
      })
      .catch(() => {})
  }, [dealId])

  async function handleGenerate() {
    setError(null)
    setLoading(true)
    try {
      const result = await generateDealRiskExtraction(dealId)
      setHasRunBefore(true)
      setGroundingStatus(result.grounding_status)
      setProviderError(result.grounding_status === 'provider_error' ? result.error ?? null : null)
      setRisks(result.grounding_status === 'provider_error' ? null : result.risks)
      onChanged()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to extract risks.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="workspace-risks">
      <Card
        title="Due Diligence Risks"
        actions={
          <button className="primary-button" onClick={handleGenerate} disabled={loading}>
            {loading ? 'Extracting…' : hasRunBefore ? 'Regenerate' : 'Extract Risks'}
          </button>
        }
      >
        <p className="page-description">
          Extracted from documents linked to this deal's target company (M7.5), grounded with citations. For the full
          Due Diligence toolkit (Ask, Checklist, Summary, Compare), use <Link to={`/companies/${targetId}/due-diligence`}>the target's Due Diligence page</Link>.
        </p>
        {error && <p className="error-message">{error}</p>}
        {loading && <LoadingState label="Analyzing documents…" />}
        {!loading && !hasRunBefore && <EmptyState title="No risk extraction run yet" description="Click Extract Risks." />}
        {!loading && hasRunBefore && groundingStatus === 'provider_error' && (
          <ErrorState
            title="AI provider unavailable"
            description={providerError ?? PROVIDER_ERROR_MESSAGES.provider_error}
          />
        )}
        {!loading && hasRunBefore && groundingStatus === 'insufficient_evidence' && (
          <EmptyState title="Insufficient evidence" description="The linked documents didn't contain enough relevant content to identify risks." />
        )}
        {!loading && hasRunBefore && groundingStatus !== 'provider_error' && risks !== null && risks.length === 0 && (
          <EmptyState title="No document-supported risks found." />
        )}
        {!loading && risks !== null && risks.length > 0 && (
          <ul className="risk-list">
            {risks.map((r, i) => (
              <li key={i}>
                <strong>{r.title}</strong> — {r.severity} <span className="risk-category">({r.category})</span>
                <p>{r.description}</p>
                <CitationList citations={r.citations} />
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

export function DealWorkspacePage() {
  const { dealId } = useParams<{ dealId: string }>()
  const id = Number(dealId)
  const [overview, setOverview] = useState<DealOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  function refreshOverview() {
    getDealOverview(id).then(setOverview).catch(() => {})
  }

  useEffect(() => {
    getDealOverview(id)
      .then(setOverview)
      .catch((err) => setError(err instanceof ApiError && err.status === 404 ? 'Deal not found.' : 'Failed to load deal.'))
  }, [id])

  if (error) return <ErrorState description={error} />
  if (!overview) return <LoadingState label="Loading deal workspace…" />

  const tabs: TabItem[] = [
    { key: 'overview', label: 'Overview', content: <OverviewTab overview={overview} dealId={id} onChanged={refreshOverview} /> },
    {
      key: 'scenario',
      label: 'Scenario & Synergies',
      content: (
        <ScenarioTab dealId={id} targetId={overview.target_company.id} buyerId={overview.buyer_company.id} onChanged={refreshOverview} />
      ),
    },
    {
      key: 'documents',
      label: 'Documents',
      content: (
        <DocumentsTab dealId={id} targetId={overview.target_company.id} buyerId={overview.buyer_company.id} onChanged={refreshOverview} />
      ),
    },
    {
      key: 'risks',
      label: 'Due Diligence & Risks',
      content: <RisksTab dealId={id} targetId={overview.target_company.id} onChanged={refreshOverview} />,
    },
    { key: 'investigation', label: 'Investigation', content: <InvestigationTab dealId={id} onChanged={refreshOverview} /> },
    { key: 'truth', label: 'Deal Truth', content: <DealTruthTab dealId={id} onChanged={refreshOverview} /> },
    { key: 'meetings', label: 'Management Meetings', content: <MeetingsTab dealId={id} onChanged={refreshOverview} /> },
    { key: 'stress', label: 'Stress Testing', content: <StressTab dealId={id} onChanged={refreshOverview} /> },
    { key: 'memory', label: 'Deal Memory', content: <MemoryTab dealId={id} onChanged={refreshOverview} /> },
  ]

  return (
    <div className="deal-workspace-page">
      <header className="page-header">
        <Link to="/deal-room" className="back-link">← Deal Room</Link>
        <h1>{overview.name}</h1>
        <p className="page-description">
          {overview.buyer_company.legal_name} acquiring {overview.target_company.legal_name} · {overview.deal_type.replace(/_/g, ' ')} ·{' '}
          <span className={`status-badge status-${overview.status}`}>{overview.status}</span>
        </p>
        <nav className="workspace-ai-links">
          <Link to={`/deal-room/${id}/deal-analyst`}>Deal Analyst</Link>
          <Link to={`/deal-room/${id}/memo`}>Deal Memo</Link>
          <Link to={`/deal-room/${id}/management-call`}>Management Call</Link>
          <Link to={`/deal-room/${id}/ic-materials`}>IC Materials</Link>
        </nav>
      </header>

      <Tabs items={tabs} defaultKey="overview" />
    </div>
  )
}
