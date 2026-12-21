import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/StateViews'
import { listDeals, type DealDraft } from '../lib/dealStore'
import { formatDateTime } from '../lib/financialFormat'
import './DealsListPage.css'

export function DealsListPage() {
  const [deals, setDeals] = useState<DealDraft[]>([])

  useEffect(() => {
    setDeals(listDeals())
  }, [])

  return (
    <div className="deals-list-page">
      <header className="page-header">
        <div className="page-header-row">
          <div>
            <h1>Deals</h1>
            <p className="page-description">
              Saved deal scenarios. Every figure shown is computed live by the backend (M4) each time you open a deal —
              only the buyer/target/terms you entered are remembered here, in this browser.
            </p>
          </div>
          <Link to="/deals/new" className="primary-button">+ New deal</Link>
        </div>
      </header>

      {deals.length === 0 ? (
        <EmptyState title="No deals yet" description="Create one to model a transaction." />
      ) : (
        deals.map((deal) => (
          <Card key={deal.id} title={deal.name}>
            <p className="deal-summary">
              Offer ${deal.inputs.offer_price_per_share}/share · created {formatDateTime(deal.createdAt)}
            </p>
            <nav className="deal-links">
              <Link to={`/deals/${deal.id}/scenarios`}>Scenarios</Link>
              <Link to={`/deals/${deal.id}/synergies`}>Synergies</Link>
            </nav>
          </Card>
        ))
      )}
    </div>
  )
}
