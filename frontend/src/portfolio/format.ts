export const pct = (x: number | null | undefined, digits = 1, sign = false): string =>
  x === null || x === undefined || !Number.isFinite(x) ? '—' : `${sign && x > 0 ? '+' : ''}${(x * 100).toFixed(digits)}%`

export const num = (x: number | null | undefined, digits = 2): string => (x === null || x === undefined || !Number.isFinite(x) ? '—' : x.toFixed(digits))

/**
 * One money format for the whole module: $ in K-less M/B (full figure below $1M), ₹ in L (lakh) / Cr (crore) with Indian grouping below ₹1L.
 * Pass compact=false only where an exact figure is needed.
 */
export function money(x: number | null | undefined, currency: string, compact = true): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return '—'
  const symbol = currency === 'INR' ? '₹' : currency === 'USD' ? '$' : `${currency} `
  const abs = Math.abs(x)
  const sign = x < 0 ? '−' : ''
  if (compact) {
    if (currency === 'INR') {
      if (abs >= 1e12) return `${sign}${symbol}${(abs / 1e12).toFixed(2)} lakh Cr`
      if (abs >= 1e7) { const cr = abs / 1e7; return `${sign}${symbol}${cr >= 100 ? Math.round(cr).toLocaleString('en-IN') : cr.toFixed(2)} Cr` }
      if (abs >= 1e5) return `${sign}${symbol}${(abs / 1e5).toFixed(2)}L`
    } else {
      if (abs >= 1e12) return `${sign}${symbol}${(abs / 1e12).toFixed(2)}T`
      if (abs >= 1e9) return `${sign}${symbol}${(abs / 1e9).toFixed(2)}B`
      if (abs >= 1e6) return `${sign}${symbol}${(abs / 1e6).toFixed(2)}M`
    }
  }
  return `${sign}${symbol}${abs.toLocaleString(currency === 'INR' ? 'en-IN' : 'en-US', { maximumFractionDigits: 0 })}`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
/** ISO date or datetime -> "03 Oct 2026". Unparseable input is returned unchanged. */
export function fdate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  return m ? `${m[3]} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : iso
}

export const tone = (x: number | null | undefined): string => (x === null || x === undefined ? '' : x > 0 ? 'pf-pos' : x < 0 ? 'pf-neg' : '')

export const PALETTE = ['#047857', '#d97706', '#10b981', '#d13b5a', '#2563eb', '#0d9488']

export const label = (key: string) => key.replace(/_/g, ' ')
