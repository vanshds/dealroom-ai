import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'

// Rules of thumb, not advice. `good` / `bad` are the limits; `higher` says which direction is better.
const RULES: Record<string, { good: number; bad: number; higher: boolean; unit: 'pct' | 'num'; why: string }> = {
  'CAGR': { good: 0.08, bad: 0, higher: true, unit: 'pct', why: 'Yearly growth. 8% or more is healthy; below 0% means money was lost.' },
  'Volatility': { good: 0.15, bad: 0.25, higher: false, unit: 'pct', why: 'How much the value swings. Smaller swings are easier to live with.' },
  'Beta': { good: 0.8, bad: 1.2, higher: false, unit: 'num', why: 'How strongly it follows the market. Above 1.2 it falls harder when the market falls.' },
  'Sharpe ratio': { good: 1, bad: 0, higher: true, unit: 'num', why: 'Return earned for the risk taken. 1 or more is good; below 0 means a safe deposit did better.' },
  'Sortino ratio': { good: 1, bad: 0, higher: true, unit: 'num', why: 'Return earned for the risk of falling. 1 or more is good; below 0 is poor.' },
  'Maximum drawdown': { good: 0.1, bad: 0.2, higher: false, unit: 'pct', why: 'The worst fall from a high point. A fall over 20% is painful.' },
  'Downside deviation': { good: 0.1, bad: 0.18, higher: false, unit: 'pct', why: 'How rough the bad days are. Lower is better.' },
  'Average correlation': { good: 0.3, bad: 0.6, higher: false, unit: 'num', why: 'Whether your stocks move together. Above 0.6 they give little protection to each other.' },
  'VaR 95% (1-day)': { good: 0.015, bad: 0.025, higher: false, unit: 'pct', why: 'The loss you would rarely exceed in one day. Smaller is safer.' },
  'CVaR 95%': { good: 0.025, bad: 0.04, higher: false, unit: 'pct', why: 'The average loss on the very worst days. Smaller is safer.' },
  'Effective holdings': { good: 8, bad: 4, higher: true, unit: 'num', why: 'How spread out your money is. Under 4 means a few stocks decide the result.' },
}

const SIGNS = { positive: '▲ Positive', neutral: '● Neutral', negative: '▼ Negative' }

export function Verdict({ name, value, shown }: { name: string; value: number | null; shown: string }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  const rule = RULES[name]
  if (!rule || value === null) return <span className="pf-dim">—</span>
  // Losses (drawdown, VaR) may arrive as negative numbers; only their size matters.
  const v = rule.higher ? value : Math.abs(value)
  const sign = (rule.higher ? v >= rule.good : v <= rule.good) ? 'positive' : (rule.higher ? v < rule.bad : v > rule.bad) ? 'negative' : 'neutral'
  const limit = (x: number) => (rule.unit === 'pct' ? `${+(x * 100).toFixed(1)}%` : `${x}`)
  return (
    <>
      <button type="button" className={`pf-verdict ${sign}`} onClick={() => setOpen(true)} title="Why?">{SIGNS[sign]}</button>
      <AnimatePresence>
        {open && (
          <motion.div className="pf-modal" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setOpen(false)}>
            <motion.div className="pf-card pf-modal-card" role="dialog" aria-modal="true" aria-label={name}
              initial={{ scale: 0.9, y: 20 }} animate={{ scale: 1, y: 0 }} exit={{ scale: 0.95 }} onClick={(e) => e.stopPropagation()}>
              <span className={`pf-verdict ${sign}`}>{SIGNS[sign]}</span>
              <h2>{name}: {shown}</h2>
              <p>{rule.why}</p>
              <p className="pf-dim">Positive: {limit(rule.good)} or {rule.higher ? 'more' : 'less'} · Negative: {rule.higher ? 'below' : 'above'} {limit(rule.bad)} · Neutral: in between. These are rules of thumb, not advice.</p>
              <button type="button" className="pf-btn primary" autoFocus onClick={() => setOpen(false)}>Got it</button>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
