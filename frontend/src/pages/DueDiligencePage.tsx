import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CitationList } from '../components/ui/CitationList'
import { Tabs } from '../components/ui/Tabs'
import { summarizeProviderError } from '../components/ui/ProviderErrorBanner'
import { EmptyState, ErrorState, GroundingBadge, LoadingState, Unavailable } from '../components/ui/StateViews'
import {
  analyzeCategory,
  askQuestion,
  compareDocuments,
  extractRisks,
  getChecklist,
  getFollowups,
  getSummary,
  listDocuments,
} from '../lib/api'
import type {
  CategoryAnalysisResult,
  DDCategory,
  DDChecklistResult,
  DDSummaryResult,
  DocumentComparisonResult,
  DueDiligenceAnswer,
  FollowUpQuestion,
  RiskExtractionResult,
} from '../types/dueDiligence'
import type { DealDocument } from '../types/documents'
import './DueDiligencePage.css'

const CATEGORY_TABS: { key: DDCategory; label: string }[] = [
  { key: 'business_overview', label: 'Business' },
  { key: 'revenue_drivers', label: 'Revenue' },
  { key: 'customer_concentration', label: 'Customers' },
  { key: 'supplier_concentration', label: 'Suppliers' },
  { key: 'management', label: 'Management' },
  { key: 'litigation', label: 'Litigation' },
  { key: 'regulatory_risk', label: 'Regulatory' },
  { key: 'financial_risk', label: 'Financial Risk' },
  { key: 'material_contracts', label: 'Contracts' },
  { key: 'accounting_policies', label: 'Accounting' },
]

function AskPanel({ companyId }: { companyId: number }) {
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(10)
  const [answer, setAnswer] = useState<DueDiligenceAnswer | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleAsk(e: React.FormEvent) {
    e.preventDefault()
    if (!question.trim()) return
    setLoading(true)
    try {
      const result = await askQuestion(companyId, question, { top_k: topK })
      setAnswer(result)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div>
      <form className="dd-ask-form" onSubmit={handleAsk}>
        <input placeholder="Ask a due diligence question…" value={question} onChange={(e) => setQuestion(e.target.value)} />
        <label>
          Top K
          <input type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(Number(e.target.value))} />
        </label>
        <button type="submit" className="primary-button" disabled={loading}>{loading ? 'Asking…' : 'Ask'}</button>
      </form>

      {answer && (
        <Card title="Answer">
          <GroundingBadge status={answer.grounding_status} />
          {answer.grounding_status === 'insufficient_evidence' ? (
            <EmptyState title="Insufficient evidence" description="The documents on file don't support an answer to this question." />
          ) : answer.grounding_status === 'provider_error' ? (
            <ErrorState description={summarizeProviderError(answer.error) ?? 'The AI provider failed.'} />
          ) : (
            <p className="dd-answer-text">{answer.answer}</p>
          )}
          <h4>Citations</h4>
          <CitationList citations={answer.citations} />
          <details className="dd-evidence-details">
            <summary>Retrieved evidence ({answer.evidence.length})</summary>
            {answer.evidence.map((e) => (
              <div key={e.chunk_id} className="dd-evidence-item">
                <strong>{e.document_title}</strong> (pages {e.page_start}–{e.page_end}, score {e.similarity_score.toFixed(2)})
                <p>{e.text}</p>
              </div>
            ))}
          </details>
        </Card>
      )}
    </div>
  )
}

function CategoryPanel({ companyId, category }: { companyId: number; category: DDCategory }) {
  const [result, setResult] = useState<CategoryAnalysisResult | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    let cancelled = false
    setState('loading')
    analyzeCategory(companyId, category)
      .then((r) => !cancelled && (setResult(r), setState('ready')))
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [companyId, category])

  if (state === 'loading') return <LoadingState />
  if (state === 'error' || !result) return <ErrorState description="Could not load this category." />

  return (
    <Card>
      <GroundingBadge status={result.grounding_status} />
      {result.grounding_status === 'provider_error' ? (
        <ErrorState title="AI provider unavailable" description={summarizeProviderError(result.error) ?? 'The last attempt failed. Retry by switching tabs or reloading.'} />
      ) : result.grounding_status === 'insufficient_evidence' ? (
        <EmptyState title="Insufficient evidence" description="No documents address this category yet." />
      ) : (
        <>
          <p>{result.summary}</p>
          <h4>Key findings</h4>
          <ul>{result.key_findings.map((f, i) => <li key={i}>{f}</li>)}</ul>
          {result.risks.length > 0 && (
            <>
              <h4>Risks</h4>
              <ul>{result.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>
            </>
          )}
          <h4>Citations</h4>
          <CitationList citations={result.citations} />
        </>
      )}
    </Card>
  )
}

function RisksPanel({ companyId }: { companyId: number }) {
  // `risks: []` means different things depending on grounding_status - a
  // real zero-risk finding (success) vs. an empty result because the AI
  // provider failed or evidence was insufficient. These must never collapse
  // into the same "No risks found" message (same rule as the Deal
  // Workspace's Risks tab).
  const [result, setResult] = useState<RiskExtractionResult | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  function load() {
    setLoading(true)
    setLoadError(null)
    extractRisks(companyId)
      .then(setResult)
      .catch(() => setLoadError('Failed to reach the risk extraction API.'))
      .finally(() => setLoading(false))
  }

  useEffect(load, [companyId]) // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <LoadingState label="Analyzing documents…" />
  if (loadError) return <ErrorState description={loadError} />
  if (!result) return <ErrorState description="No result returned." />

  if (result.grounding_status === 'provider_error') {
    return (
      <>
        <ErrorState title="AI provider unavailable" description={summarizeProviderError(result.error) ?? 'The last attempt failed. Retry below.'} />
        <button className="primary-button" onClick={load}>Retry</button>
      </>
    )
  }
  if (result.grounding_status === 'insufficient_evidence') {
    return <EmptyState title="Insufficient evidence" description="The linked documents didn't contain enough relevant content to identify risks." />
  }
  if (result.risks.length === 0) return <EmptyState title="No document-supported risks found." />

  return (
    <div className="risks-grid">
      {result.risks.map((risk, i) => (
        <Card key={i} title={risk.title}>
          <span className={`severity-badge severity-${risk.severity}`}>{risk.severity}</span>
          <p>{risk.description}</p>
          <CitationList citations={risk.citations} />
        </Card>
      ))}
    </div>
  )
}

function ChecklistPanel({ companyId }: { companyId: number }) {
  const [result, setResult] = useState<DDChecklistResult | null>(null)
  useEffect(() => {
    getChecklist(companyId).then(setResult)
  }, [companyId])

  if (!result) return <LoadingState />

  return (
    <table className="checklist-table">
      <thead><tr><th>Category</th><th>Question</th><th>Status</th><th>Answer</th></tr></thead>
      <tbody>
        {result.items.map((item) => (
          <tr key={item.category}>
            <td>{item.category}</td>
            <td>{item.question}</td>
            <td><span className={`checklist-status checklist-${item.status}`}>{item.status.replace(/_/g, ' ')}</span></td>
            <td>{item.answer ?? <Unavailable />}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function SummaryPanel({ companyId }: { companyId: number }) {
  const [result, setResult] = useState<DDSummaryResult | null>(null)
  useEffect(() => {
    getSummary(companyId).then(setResult)
  }, [companyId])

  if (!result) return <LoadingState />

  const sections = [
    result.business, result.financial, result.customers, result.suppliers,
    result.operations, result.management, result.legal_regulatory, result.strategic,
  ]

  return (
    <div>
      <Card title="Executive summary"><p>{result.executive_summary}</p></Card>
      <Card title="Sections">
        {sections.map((s) => (
          <div key={s.title} className="summary-section">
            <h4>{s.title} <GroundingBadge status={s.grounding_status} /></h4>
            <p>{s.summary ?? <Unavailable />}</p>
          </div>
        ))}
      </Card>
      <Card title="Key risks">
        {result.key_risks.length === 0 ? <EmptyState title="No risks identified." /> : <ul>{result.key_risks.map((r, i) => <li key={i}>{r}</li>)}</ul>}
      </Card>
      <Card title="Information gaps">
        {result.information_gaps.length === 0 ? <EmptyState title="No information gaps." /> : (
          <ul>{result.information_gaps.map((g, i) => <li key={i}>{g.question}</li>)}</ul>
        )}
      </Card>
    </div>
  )
}

function FollowupsPanel({ companyId }: { companyId: number }) {
  const [questions, setQuestions] = useState<FollowUpQuestion[] | null>(null)
  useEffect(() => {
    getFollowups(companyId).then((r) => setQuestions(r.questions))
  }, [companyId])

  if (!questions) return <LoadingState />
  if (questions.length === 0) return <EmptyState title="No follow-up questions generated." />

  return (
    <div className="risks-grid">
      {questions.map((q, i) => (
        <Card key={i} title={q.question}>
          <p className="followup-category">{q.category}</p>
          <p>{q.source_finding}</p>
          <CitationList citations={q.citations} />
        </Card>
      ))}
    </div>
  )
}

function ComparePanel({ companyId }: { companyId: number }) {
  const [documents, setDocuments] = useState<DealDocument[]>([])
  const [docA, setDocA] = useState<number | ''>('')
  const [docB, setDocB] = useState<number | ''>('')
  const [result, setResult] = useState<DocumentComparisonResult | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    listDocuments({ company_id: companyId, page_size: 100 }).then((r) => setDocuments(r.items.filter((d) => d.status === 'processed')))
  }, [companyId])

  async function handleCompare() {
    if (!docA || !docB) return
    setLoading(true)
    try {
      setResult(await compareDocuments(companyId, Number(docA), Number(docB)))
    } finally {
      setLoading(false)
    }
  }

  const changeGroups: [string, keyof DocumentComparisonResult][] = [
    ['Newly mentioned topics', 'newly_mentioned_topics'],
    ['Removed topics', 'removed_topics'],
    ['Changed statements', 'changed_statements'],
    ['Changed risks', 'changed_risks'],
    ['Changed guidance', 'changed_guidance'],
    ['Changed strategic priorities', 'changed_strategic_priorities'],
  ]

  return (
    <div>
      <Card title="Compare two documents">
        <div className="compare-form">
          <select value={docA} onChange={(e) => setDocA(Number(e.target.value))}>
            <option value="">Document A…</option>
            {documents.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
          </select>
          <span>vs</span>
          <select value={docB} onChange={(e) => setDocB(Number(e.target.value))}>
            <option value="">Document B…</option>
            {documents.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
          </select>
          <button className="primary-button" onClick={handleCompare} disabled={!docA || !docB || loading}>{loading ? 'Comparing…' : 'Compare'}</button>
        </div>
      </Card>

      {result && (
        result.grounding_status === 'insufficient_evidence' ? (
          <EmptyState title="Insufficient evidence to compare" description="Not enough processed content in one or both documents." />
        ) : (
          changeGroups.map(([label, key]) => {
            const items = result[key] as { description: string; citations: import('../types/dueDiligence').Citation[] }[]
            return (
              <Card key={key} title={`${label} (${items.length})`}>
                {items.length === 0 ? <EmptyState title="None found." /> : items.map((item, i) => (
                  <div key={i} className="compare-item">
                    <p>{item.description}</p>
                    <CitationList citations={item.citations} />
                  </div>
                ))}
              </Card>
            )
          })
        )
      )}
    </div>
  )
}

export function DueDiligencePage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  if (!id) return <ErrorState description="Invalid company." />

  return (
    <div className="due-diligence-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← Back</Link>
        <h1>Due Diligence Copilot</h1>
        <p className="page-description">Every answer is grounded in retrieved document evidence (M7) — insufficient evidence is always shown plainly, never guessed.</p>
      </header>

      <Tabs
        items={[
          { key: 'ask', label: 'Ask', content: <AskPanel companyId={id} /> },
          ...CATEGORY_TABS.map((t) => ({ key: t.key, label: t.label, content: <CategoryPanel companyId={id} category={t.key} /> })),
          { key: 'risks', label: 'Risks', content: <RisksPanel companyId={id} /> },
          { key: 'checklist', label: 'Checklist', content: <ChecklistPanel companyId={id} /> },
          { key: 'summary', label: 'Summary', content: <SummaryPanel companyId={id} /> },
          { key: 'followups', label: 'Follow-ups', content: <FollowupsPanel companyId={id} /> },
          { key: 'compare', label: 'Compare', content: <ComparePanel companyId={id} /> },
        ]}
      />
    </div>
  )
}
