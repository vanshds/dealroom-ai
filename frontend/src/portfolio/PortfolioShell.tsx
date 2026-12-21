import { clearCache } from './cache'
import { MotionConfig, motion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { Navigate, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { getJson, request } from '../lib/api/client'
import { DISCLAIMER } from './ui'
import { Candles } from './Candles'
import './portfolio.css'

const MENU = [
  { title: 'Your money', items: [
    { to: '/portfolio', name: 'Overview', help: 'How you are doing', end: true },
    { to: '/portfolio/list', name: 'My portfolios', help: 'Open, edit or delete' },
    { to: '/portfolio/new', name: 'New portfolio', help: 'Add stocks and a date' },
  ] },
  { title: 'Explore', items: [
    { to: '/portfolio/research', name: 'Research a stock', help: 'Facts about one company' },
    { to: '/portfolio/compare', name: 'Compare', help: 'Portfolios side by side' },
    { to: '/portfolio/ranking', name: 'Ranking', help: 'Which has done best' },
  ] },
  { title: 'Keep watch', items: [
    { to: '/portfolio/algo', name: 'Trading rules', help: 'Test a rule on past prices' },
  ] },
]

/** Standalone shell for Portfolio AI: its own dark analytics chrome, independent of the DealRoom AppShell. */
export function PortfolioShell() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  // undefined = still checking, null = signed out
  const [email, setEmail] = useState<string | null | undefined>(undefined)
  useEffect(() => {
    getJson<{ email: string }>('/api/v1/auth/me').then((u) => setEmail(u.email), () => setEmail(null))
  }, [pathname])
  const logout = async () => {
    await request('/api/v1/auth/logout', { method: 'POST' })
    clearCache()
    setEmail(null)
    navigate('/login')
  }
  useEffect(() => {
    const previous = document.title
    document.title = 'Portfolio AI — Financial Intelligence'
    return () => { document.title = previous }
  }, [])
  if (email === undefined) return <div className="pf-root" />
  if (email === null) return <Navigate to="/login" replace state={{ from: pathname }} />
  return (
    <MotionConfig reducedMotion="user">
    <div className="pf-root">
      <Candles className="pf-bg-candles" />
      <aside className="pf-side">
        <div className="pf-logo">Portfolio AI</div>
        {MENU.map((group) => (
          <nav className="pf-group" key={group.title} aria-label={group.title}>
            <h4>{group.title}</h4>
            {group.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className="pf-item">
                {({ isActive }) => (
                  <>
                    {isActive && <motion.span layoutId="pf-pill" className="pf-pill" transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
                    <b>{item.name}</b>
                    <small>{item.help}</small>
                  </>
                )}
              </NavLink>
            ))}
          </nav>
        ))}
        <div className="pf-side-foot">
          <span title={email}>{email}</span>
          <button type="button" className="pf-btn sm" onClick={logout}>Log out</button>
          <NavLink to="/">Home</NavLink>
          <NavLink to="/deal-room">DealRoom AI →</NavLink>
        </div>
      </aside>
      <main className="pf-main">
        <motion.div key={pathname} initial={{ opacity: 0, x: 36, filter: 'blur(6px)' }} animate={{ opacity: 1, x: 0, filter: 'blur(0px)' }} transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}>
          <Outlet />
        </motion.div>
        <p className="pf-disclaimer">{DISCLAIMER}</p>
      </main>
    </div>
    </MotionConfig>
  )
}
