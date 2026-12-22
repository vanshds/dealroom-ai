import { useEffect, useState, type ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { getJson } from '../lib/api/client'

/** Sends signed-out visitors to the login page (and back afterwards). Used for the DealRoom workspace; the API enforces the same rule. */
export function RequireLogin({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const [state, setState] = useState<'checking' | 'in' | 'out' | 'denied'>('checking')
  useEffect(() => {
    getJson<{ email: string; dealroom: boolean }>('/api/v1/auth/me').then((u) => setState(u.dealroom === false ? 'denied' : 'in'), () => setState('out'))
  }, [pathname])
  if (state === 'checking') return <div style={{ minHeight: '100vh' }} />
  if (state === 'out') return <Navigate to="/login" replace state={{ from: pathname }} />
  if (state === 'denied') return <div style={{ minHeight: '100vh', padding: 40 }}><h1>Team workspace</h1><p>The DealRoom workspace is limited to the DealRoom team. Your account can use Portfolio AI.</p><Link to="/portfolio">Go to Portfolio AI</Link></div>
  return <>{children}</>
}
