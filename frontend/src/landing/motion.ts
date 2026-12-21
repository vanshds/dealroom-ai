import { useEffect, useRef, useState } from 'react'
import { INDICES, TICKER_TAPE } from './data'

/*
 * Simulated market motion for the public homepage. These are NOT live prices: they random-walk around the illustrative
 * demo data in data.ts purely to give the page the feel of a trading screen, and the page labels them as simulated.
 */

export interface Live { level: number; change: number; tick: number; dir: 1 | -1 }

const seed = <T extends { change: number }>(items: T[], pick: (t: T) => number): Live[] => items.map((t) => ({ level: pick(t), change: t.change, tick: 0, dir: 1 as const }))

export function useDemoMarket(intervalMs = 1100) {
  const [indices, setIndices] = useState<Live[]>(() => seed(INDICES, (i) => i.level))
  const [tape, setTape] = useState<Live[]>(() => seed(TICKER_TAPE, (q) => q.price))
  const ref = useRef({ indices, tape })
  ref.current = { indices, tape }

  useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
    const step = (arr: Live[]): Live[] => {
      const next = arr.slice()
      const n = 1 + Math.floor(Math.random() * 2)
      for (let k = 0; k < n; k++) {
        const i = Math.floor(Math.random() * next.length)
        const move = (Math.random() - 0.5) * 0.0016  // up to ±0.08% per tick
        const cur = next[i]
        next[i] = { level: cur.level * (1 + move), change: cur.change + move * 100, tick: cur.tick + 1, dir: move >= 0 ? 1 : -1 }
      }
      return next
    }
    const id = window.setInterval(() => {
      if (document.visibilityState === 'hidden') return
      setIndices((a) => step(a))
      setTape((a) => step(a))
    }, intervalMs)
    return () => window.clearInterval(id)
  }, [intervalMs])

  return { indices, tape }
}
