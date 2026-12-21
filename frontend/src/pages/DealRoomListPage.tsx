import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/StateViews'
import { ApiError, listDeals } from '../lib/api'
import { formatDate } from '../lib/financialFormat'
import type { Deal } from '../types/dealWorkspace'
import './DealRoomListPage.css'

const STATUS_LABELS: Record<string, string> = {
  draft: 'Draft', active: 'Active', closed: 'Closed', archived: 'Archived',
}

export function DealRoomListPage() {
  const [deals, setDeals] = useState<Deal[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listDeals(1, 50)
      .then((r) => setDeals(r.items))
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Failed to load deals.'))
  }, [])

  return (
    <div className="deal-room-list-page">
      <header className="page-header">
        <div className="page-header-row">
          <div>
            <h1>Deal Room</h1>
            <p className="page-description">
              Persistent M&amp;A deals. Each deal keeps its own saved scenarios, linked documents, due diligence
              findings, and AI-generated analyst outputs — all backed by the database, not this browser.
            </p>
          </div>
          <Link to="/deal-room/new" className="primary-button">+ New deal</Link>
        </div>
      </header>

      {deals === null && !error && <LoadingState label="Loading deals…" />}
      {error && <ErrorState description={error} />}

      {deals !== null && deals.length === 0 && (
        <EmptyState title="No deals yet" description="Create one from here, or from a Company page." />
      )}

      {deals !== null &&
        deals.map((deal) => (
          <Card key={deal.id} title={deal.name}>
            <p className="deal-summary">
              <span className={`status-badge status-${deal.status}`}>{STATUS_LABELS[deal.status] ?? deal.status}</span>
              {' · '}
              {deal.deal_type.replace(/_/g, ' ')} · created {formatDate(deal.created_at)}
            </p>
            <Link to={`/deal-room/${deal.id}`} className="deal-open-link">Open workspace →</Link>
          </Card>
        ))}
    </div>
  )
}
