import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getHealth } from '../lib/api'
import '../App.css'

const WORKFLOW_STAGES = [
  'Target Screening',
  'Company Intelligence',
  'Financial Analysis',
  'Comparable Companies',
  'Valuation',
  'Deal Modeling',
  'Synergy Simulation',
  'Due Diligence',
  'AI Deal Analyst',
  'Deal Outputs',
] as const

const STAGE_ROUTES: Partial<Record<(typeof WORKFLOW_STAGES)[number], string>> = {
  'Target Screening': '/screening',
  'Company Intelligence': '/companies',
  'Synergy Simulation': '/synergy',
  'Deal Modeling': '/deal-modeling',
}

type BackendStatus = 'checking' | 'online' | 'offline'

export function HomePage() {
  const [backendStatus, setBackendStatus] = useState<BackendStatus>('checking')

  useEffect(() => {
    getHealth()
      .then(() => setBackendStatus('online'))
      .catch(() => setBackendStatus('offline'))
  }, [])

  return (
    <div className="app-shell">
      <header className="app-header">
        <h1>DealRoom AI</h1>
        <p className="tagline">M&amp;A Deal Intelligence &amp; Execution OS</p>
        <span className={`status-pill status-${backendStatus}`}>
          backend: {backendStatus}
        </span>
      </header>

      <main>
        <p className="foundation-note">
          The workflow stages below are placeholders for future development, except where
          linked to an implemented page.
        </p>
        <ol className="workflow-stages">
          {WORKFLOW_STAGES.map((stage) => {
            const route = STAGE_ROUTES[stage]
            return (
              <li key={stage}>
                {route ? <Link to={route}>{stage}</Link> : stage}
              </li>
            )
          })}
        </ol>
      </main>
    </div>
  )
}
