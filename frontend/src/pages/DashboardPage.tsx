import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { MetricGrid } from '../components/ui/MetricTile'
import { EmptyState, ErrorState, LoadingState, Unavailable } from '../components/ui/StateViews'
import { getCompanies, getUniverseStats, listDocuments, type CompanyUniverseStats } from '../lib/api'
import { formatCount, formatDateTime } from '../lib/financialFormat'
import type { DealDocument } from '../types/documents'
import './DashboardPage.css'

interface DashboardData {
  totalCompanies: number
  totalDocuments: number
  documentsByStatus: Record<string, number>
  recentDocuments: DealDocument[]
  universeStats: CompanyUniverseStats | null
}

export function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    let cancelled = false
    setState('loading')

    Promise.all([
      getCompanies({ page: 1, page_size: 1 }),
      listDocuments({ page: 1, page_size: 100 }),
      getUniverseStats().catch(() => null), // optional - dashboard still works if this one aggregate is down
    ])
      .then(([companies, documents, universeStats]) => {
        if (cancelled) return
        const documentsByStatus: Record<string, number> = {}
        for (const doc of documents.items) {
          documentsByStatus[doc.status] = (documentsByStatus[doc.status] ?? 0) + 1
        }
        setData({
          totalCompanies: companies.total,
          totalDocuments: documents.total,
          documentsByStatus,
          recentDocuments: [...documents.items].sort((a, b) => b.uploaded_at.localeCompare(a.uploaded_at)).slice(0, 5),
          universeStats,
        })
        setState('ready')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })

    return () => {
      cancelled = true
    }
  }, [])

  if (state === 'loading') return <LoadingState label="Loading dashboard…" />
  if (state === 'error' || !data) return <ErrorState description="Could not load dashboard data from the backend." />

  return (
    <div className="dashboard-page">
      <header className="page-header">
        <h1>Dashboard</h1>
        <p className="page-description">An overview of your deal universe. Metrics with no backing API are shown as Unavailable, never invented.</p>
      </header>

      <Card title="Universe">
        <MetricGrid>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Total companies</span>
            <span className="dashboard-metric-value">{formatCount(data.totalCompanies)}</span>
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Companies with financial data</span>
            {data.universeStats ? (
              <span className="dashboard-metric-value">{formatCount(data.universeStats.companies_with_financial_data)}</span>
            ) : (
              <Unavailable reason="aggregate endpoint unreachable" />
            )}
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Total documents</span>
            <span className="dashboard-metric-value">{formatCount(data.totalDocuments)}</span>
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Companies with market data</span>
            {data.universeStats ? (
              <span className="dashboard-metric-value">{formatCount(data.universeStats.companies_with_market_data)}</span>
            ) : (
              <Unavailable reason="aggregate endpoint unreachable" />
            )}
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">DCF-ready companies</span>
            {data.universeStats ? (
              <span className="dashboard-metric-value">{formatCount(data.universeStats.dcf_ready_companies)}</span>
            ) : (
              <Unavailable reason="aggregate endpoint unreachable" />
            )}
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Comps-ready companies</span>
            {data.universeStats ? (
              <span className="dashboard-metric-value">{formatCount(data.universeStats.comps_ready_companies)}</span>
            ) : (
              <Unavailable reason="aggregate endpoint unreachable" />
            )}
          </div>
          <div className="dashboard-metric">
            <span className="dashboard-metric-label">Full valuation-ready companies</span>
            {data.universeStats ? (
              <span className="dashboard-metric-value">{formatCount(data.universeStats.full_valuation_ready_companies)}</span>
            ) : (
              <Unavailable reason="aggregate endpoint unreachable" />
            )}
          </div>
        </MetricGrid>
      </Card>

      <Card title="Document / DD status (most recent 100 documents)">
        {Object.keys(data.documentsByStatus).length === 0 ? (
          <EmptyState title="No documents uploaded yet." description="Upload documents from a company's Documents page." />
        ) : (
          <MetricGrid>
            {Object.entries(data.documentsByStatus).map(([status, count]) => (
              <div className="dashboard-metric" key={status}>
                <span className="dashboard-metric-label">{status}</span>
                <span className="dashboard-metric-value">{count}</span>
              </div>
            ))}
          </MetricGrid>
        )}
      </Card>

      <Card title="Recent activity (most recently uploaded documents)">
        {data.recentDocuments.length === 0 ? (
          <EmptyState title="No recent activity." />
        ) : (
          <ul className="recent-activity-list">
            {data.recentDocuments.map((doc) => (
              <li key={doc.id}>
                <Link to={`/companies/${doc.company_id}/documents`}>{doc.title}</Link>
                <span className="recent-activity-meta">{doc.status} · uploaded {formatDateTime(doc.uploaded_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}
