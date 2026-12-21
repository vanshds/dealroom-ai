import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import './AppShell.css'

// Routes with a real, unique top-level page get NavLink (so the sidebar can
// highlight them as active).
const PRIMARY_NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard' },
  { to: '/companies', label: 'Companies' },
  { to: '/screening', label: 'Screening' },
  { to: '/deal-room', label: 'Deal Room' },
  { to: '/synergy', label: 'Synergy Simulator' },
]

// Financials/Valuation/Documents/Due Diligence/Deal Analyst are all
// company-scoped pages with no meaningful "no company selected" view, so
// they route to the company picker with a `goto` hint: CompanyIntelligencePage
// shows a banner and sends the user straight into that section as soon as
// they pick a company, instead of landing on the plain company detail page.
// Rendered as plain links; they are highlighted from the current URL's section
// (see activeScopedSection) rather than by route match, since they all share /companies.
const COMPANY_SCOPED_NAV_ITEMS = [
  { to: '/companies?goto=financials', label: 'Financials' },
  { to: '/companies?goto=valuation', label: 'Valuation' },
  { to: '/companies?goto=documents', label: 'Documents' },
  { to: '/companies?goto=due-diligence', label: 'Due Diligence' },
  { to: '/companies?goto=deal-analyst', label: 'Deal Analyst' },
]

// Which company-scoped section (if any) the current URL belongs to, so the
// sidebar highlights it instead of the generic "Companies" entry.
const SECTION_BY_SEGMENT: Record<string, string> = {
  financials: 'Financials',
  analysis: 'Financials',
  valuation: 'Valuation',
  comps: 'Valuation',
  documents: 'Documents',
  'due-diligence': 'Due Diligence',
  'deal-analyst': 'Deal Analyst',
}

function activeScopedSection(pathname: string): string | null {
  const segments = pathname.split('/').filter(Boolean)
  if (segments[0] === 'documents') return 'Documents' // /documents/:id viewer
  if (segments[0] !== 'companies' || segments.length < 3) return null
  return SECTION_BY_SEGMENT[segments[2]] ?? null
}

function humanizeSegment(segment: string): string {
  return segment
    .replace(/-/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

function Breadcrumbs() {
  const location = useLocation()
  const segments = location.pathname.split('/').filter(Boolean)

  if (segments.length === 0) return null

  const paths = segments.map((_, index) => `/${segments.slice(0, index + 1).join('/')}`)

  return (
    <nav className="breadcrumbs" aria-label="Breadcrumb">
      <NavLink to="/dashboard">Home</NavLink>
      {segments.map((segment, index) => {
        const path = paths[index]
        const isLast = index === segments.length - 1
        const isId = /^\d+$/.test(segment)
        const label = isId ? `#${segment}` : humanizeSegment(segment)
        return (
          <span key={path}>
            <span className="breadcrumb-sep">/</span>
            {isLast ? <span className="breadcrumb-current">{label}</span> : <NavLink to={path}>{label}</NavLink>}
          </span>
        )
      })}
    </nav>
  )
}

export function AppShell() {
  const { pathname } = useLocation()
  // Arriving from the homepage's cinematic entry: fade the workspace in from black, once.
  const [arrivedFromEntry] = useState(() => {
    try {
      const flag = sessionStorage.getItem('dealroom:entered') === '1'
      if (flag) sessionStorage.removeItem('dealroom:entered')
      return flag
    } catch {
      return false
    }
  })
  const activeSection = activeScopedSection(pathname)
  return (
    <div className={`app-shell-layout ${arrivedFromEntry ? 'app-shell-arrive' : ''}`}>
      <aside className="app-sidebar">
        <div className="app-sidebar-brand">
          <span className="brand-mark">DR</span>
          <span className="brand-name">DealRoom AI</span>
        </div>
        <nav className="app-sidebar-nav">
          {PRIMARY_NAV_ITEMS.map((item) => (
            <NavLink
              key={item.label}
              to={item.to}
              className={({ isActive }) => {
                // "Companies" must not stay lit while on a company sub-section that has its own sidebar entry.
                const active = item.to === '/companies' ? isActive && !activeSection : isActive
                return `sidebar-link ${active ? 'sidebar-link-active' : ''}`
              }}
              end={item.to === '/dashboard'}
            >
              {item.label}
            </NavLink>
          ))}
          <div className="sidebar-divider" />
          {COMPANY_SCOPED_NAV_ITEMS.map((item) => (
            <Link
              key={item.label}
              to={item.to}
              className={`sidebar-link ${activeSection === item.label ? 'sidebar-link-active' : ''}`}
              aria-current={activeSection === item.label ? 'page' : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="app-main-column">
        <header className="app-topbar">
          <Breadcrumbs />
        </header>
        <main className="app-main-content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
