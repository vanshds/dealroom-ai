import { ProviderErrorBanner } from '../components/ui/ProviderErrorBanner'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { CitationList } from '../components/ui/CitationList'
import { EmptyState, LoadingState } from '../components/ui/StateViews'
import { ApiError, generateManagementCallForDeal, generateManagementCallPrep } from '../lib/api'
import type { ManagementCallResult, ManagementQuestion, ManagementQuestionCategory } from '../types/dealAnalyst'
import './ManagementCallPage.css'

type MarkStatus = 'unanswered' | 'discussed' | 'follow-up'

const CATEGORY_ORDER: ManagementQuestionCategory[] = ['financial', 'commercial', 'operational', 'legal', 'strategic', 'transaction']
const CATEGORY_LABELS: Record<ManagementQuestionCategory, string> = {
  financial: 'Financial', commercial: 'Commercial', operational: 'Operational',
  legal: 'Legal', strategic: 'Strategic', transaction: 'Transaction',
}

function marksKey(companyId: number): string {
  return `dealroom.mgmtCallMarks.${companyId}`
}

function loadMarks(companyId: number): Record<string, MarkStatus> {
  try {
    return JSON.parse(localStorage.getItem(marksKey(companyId)) ?? '{}')
  } catch {
    return {}
  }
}

function saveMarks(companyId: number, marks: Record<string, MarkStatus>) {
  try {
    localStorage.setItem(marksKey(companyId), JSON.stringify(marks))
  } catch {
    // ignore - marks just won't persist
  }
}

export function ManagementCallPage() {
  const { companyId, dealId } = useParams<{ companyId?: string; dealId?: string }>()
  const isDealScoped = dealId !== undefined
  const id = Number(companyId ?? dealId)
  const backLink = isDealScoped ? `/deal-room/${id}/deal-analyst` : `/companies/${id}/deal-analyst`
  const [result, setResult] = useState<ManagementCallResult | null>(null)
  const [marks, setMarks] = useState<Record<string, MarkStatus>>({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setMarks(loadMarks(id))
  }, [id])

  async function handleGenerate() {
    setError(null)
    setLoading(true)
    try {
      setResult(isDealScoped ? await generateManagementCallForDeal(id) : await generateManagementCallPrep({ company_id: id }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to generate management call prep.')
    } finally {
      setLoading(false)
    }
  }

  function setMark(question: string, status: MarkStatus) {
    const next = { ...marks, [question]: status }
    setMarks(next)
    saveMarks(id, next)
  }

  return (
    <div className="management-call-page">
      <header className="page-header">
        <Link to={backLink} className="back-link">← Deal Analyst</Link>
        <h1>Management Call Prep</h1>
        <p className="page-description">
          Marking a question's status is saved only in this browser — there is no backend persistence for call notes.
        </p>
        <button className="primary-button" onClick={handleGenerate} disabled={loading}>
          {loading ? 'Generating…' : result ? 'Regenerate' : 'Generate Management Call Prep'}
        </button>
        {error && <p className="error-message">{error}</p>}
      </header>

      {loading && <LoadingState label="Preparing questions…" />}
      {!loading && !result && <EmptyState title="No questions yet" description="Click Generate above." />}

      {result && result.grounding_status === 'provider_error' && <ProviderErrorBanner error={result.error} />}

      {result && result.grounding_status !== 'provider_error' && result.questions.length === 0 && <EmptyState title="No questions generated" description="No structured facts or evidence supported a real question." />}

      {result &&
        CATEGORY_ORDER.map((category) => {
          const questions = result.questions.filter((q) => q.category === category)
          if (questions.length === 0) return null
          return (
            <Card key={category} title={`${CATEGORY_LABELS[category]} (${questions.length})`}>
              {questions.map((q: ManagementQuestion, i) => {
                const status = marks[q.question] ?? 'unanswered'
                return (
                  <div key={i} className="mgmt-question">
                    <div className="mgmt-question-header">
                      <p className="mgmt-question-text">{q.question}</p>
                      <span className={`priority-badge priority-${q.priority}`}>{q.priority}</span>
                    </div>
                    <p className="mgmt-rationale">{q.rationale}</p>
                    <CitationList citations={q.evidence} />
                    <div className="mgmt-mark-row">
                      {(['unanswered', 'discussed', 'follow-up'] as MarkStatus[]).map((s) => (
                        <button
                          key={s}
                          className={status === s ? 'mark-active' : ''}
                          onClick={() => setMark(q.question, s)}
                        >
                          {s}
                        </button>
                      ))}
                    </div>
                  </div>
                )
              })}
            </Card>
          )
        })}
    </div>
  )
}
