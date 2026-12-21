import { clearCache } from './cache'
import { useState, type FormEvent } from 'react'
import { motion } from 'framer-motion'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { postJson } from '../lib/api/client'
import { errorMessage } from '../lib/api/portfolio'
import { Candles } from './Candles'
import './portfolio.css'

export function LoginPage() {
  const navigate = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/portfolio'
  const [signup, setSignup] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await postJson(`/api/v1/auth/${signup ? 'register' : 'login'}`, { email, password })
      clearCache()
      navigate(from, { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pf-root">
      <div className="pf-auth">
      <div className="pf-auth-art">
        <h2>Know how your money would have done.</h2>
        <ul><li>Build a portfolio in a minute</li><li>Test it against real past prices</li><li>Come back any time, it stays saved</li></ul>
        <Candles />
      </div>
      <motion.div className="pf-login" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}>
        <h1 className="pf-h1">{signup ? 'Create your account' : 'Log in'}</h1>
        <p className="pf-sub">Your portfolios are saved to your account.</p>
        {error && <div className="pf-banner" role="alert">{error}</div>}
        <form onSubmit={submit}>
          <div className="pf-field"><label htmlFor="email">Email</label>
            <input id="email" className="pf-input" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          <div className="pf-field"><label htmlFor="password">Password{signup && ' (at least 8 characters)'}</label>
            <input id="password" className="pf-input" type="password" autoComplete={signup ? 'new-password' : 'current-password'} required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          <button className="pf-btn primary" disabled={busy}>{busy ? 'Please wait…' : signup ? 'Create account' : 'Log in'}</button>
        </form>
        <p>{signup ? 'Already have an account?' : 'New here?'}{' '}
          <button type="button" className="pf-link" onClick={() => { setSignup(!signup); setError(null) }}>{signup ? 'Log in' : 'Create an account'}</button></p>
        <p><Link to="/" className="pf-dim">← Back to home</Link></p>
      </motion.div>
      </div>
    </div>
  )
}
