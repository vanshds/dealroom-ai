import { useEffect, useState, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { getJson } from '../lib/api/client'

/** Sends signed-out visitors to the login page (and back afterwards). Used for the DealRoom workspace; the API enforces the same rule. */
export function RequireLogin({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const [state, setState] = useState<'checking' | 'in' | 'out'>('checking')
  useEffect(() => {
    getJson<{ email: string }>('/api/v1/auth/me').then(() => setState('in'), () => setState('out'))
  }, [pathname])
  if (state === 'checking') return <div style={{ minHeight: '100vh' }} />
  if (state === 'out') return <Navigate to="/login" replace state={{ from: pathname }} />
  return <>{children}</>
}
