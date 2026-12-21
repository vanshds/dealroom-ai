import { motion, useReducedMotion } from 'framer-motion'

// Decorative only: a fixed, made-up price path (not market data).
const PATH = [30, 38, 34, 46, 42, 55, 61, 52, 58, 70, 66, 78, 72, 84, 92, 86]
const CANDLES = PATH.slice(1).map((close, i) => ({ open: PATH[i], close }))

export function Candles({ className = '' }: { className?: string }) {
  const still = useReducedMotion()
  return (
    <svg className={`pf-candles ${className}`} viewBox="0 0 300 110" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
      {CANDLES.map(({ open, close }, i) => {
        const up = close >= open
        const top = 106 - Math.max(open, close)
        const height = Math.max(Math.abs(close - open), 4)
        const x = 8 + i * 19.5
        return (
          <motion.g key={i} className={up ? 'up' : 'down'} initial={{ opacity: 0, y: 30 }}
            animate={still ? { opacity: 1, y: 0 } : { opacity: 1, y: [0, -6, 0] }}
            transition={{ opacity: { delay: i * 0.07 }, y: { delay: i * 0.18, duration: 3.6, repeat: Infinity, ease: 'easeInOut' } }}>
            <line x1={x + 5} x2={x + 5} y1={top - 7} y2={top + height + 7} strokeWidth="1.5" />
            <rect x={x} y={top} width="10" height={height} rx="2" />
          </motion.g>
        )
      })}
    </svg>
  )
}
