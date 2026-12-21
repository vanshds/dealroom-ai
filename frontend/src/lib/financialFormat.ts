// Centralized financial number formatting (Part 4 of the data-completeness
// sprint). Every page must use these functions instead of its own
// `toLocaleString(...)` call - the bug this fixes was `toLocaleString`
// with an `undefined` locale, which resolves to whatever locale the
// browser/OS is set to (e.g. en-IN's 2,33,55,00,00,000 lakh/crore
// grouping) instead of the US financial convention this app is written for.
// Every formatter here pins `'en-US'` explicitly and never leaves it to
// runtime/environment defaults.

const LOCALE = 'en-US'

function toNumber(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) ? n : null
}

/**
 * Large-magnitude dollar amounts (market cap, enterprise value, transaction
 * value, revenue, etc.) in K/M/B/T scale notation - never a fully expanded
 * grouped number. Round figures drop trailing zero decimals ($50M, not
 * $50.00M); non-round figures keep exactly 2 decimals ($233.55B).
 */
export function formatCurrencyCompact(value: string | number | null | undefined): string {
  const n = toNumber(value)
  if (n === null) return '—'

  const sign = n < 0 ? '-' : ''
  const abs = Math.abs(n)

  let scaled: number
  let suffix: string
  if (abs >= 1e12) {
    scaled = abs / 1e12
    suffix = 'T'
  } else if (abs >= 1e9) {
    scaled = abs / 1e9
    suffix = 'B'
  } else if (abs >= 1e6) {
    scaled = abs / 1e6
    suffix = 'M'
  } else if (abs >= 1e3) {
    scaled = abs / 1e3
    suffix = 'K'
  } else {
    // Sub-thousand dollar amounts: plain currency, no scale suffix.
    return `${sign}$${abs.toLocaleString(LOCALE, { maximumFractionDigits: 2 })}`
  }

  const rounded = Math.round(scaled * 100) / 100
  const formatted = Number.isInteger(rounded)
    ? rounded.toLocaleString(LOCALE)
    : rounded.toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })

  return `${sign}$${formatted}${suffix}`
}

/** A per-share price or EPS figure - always plain currency with 2 decimals, never scale-compacted. */
export function formatPrice(value: string | number | null | undefined): string {
  const n = toNumber(value)
  if (n === null) return '—'
  const sign = n < 0 ? '-' : ''
  return `${sign}$${Math.abs(n).toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** A decimal fraction (0.127) rendered as a percentage (12.7%). */
export function formatPercent(value: string | number | null | undefined, digits = 1): string {
  const n = toNumber(value)
  if (n === null) return '—'
  return `${(n * 100).toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`
}

/** A valuation multiple (34.09 -> "34.09x"). */
export function formatMultiple(value: string | number | null | undefined, digits = 1): string {
  const n = toNumber(value)
  if (n === null) return '—'
  return `${n.toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits })}x`
}

/** A share count - compact scale notation like a dollar amount, but no $ sign (1.73B, 14.95M). */
export function formatShares(value: string | number | null | undefined): string {
  const n = toNumber(value)
  if (n === null) return '—'
  const compact = formatCurrencyCompact(n)
  return compact === '—' ? compact : compact.replace('$', '')
}

/** A plain count/integer with US grouping (1,250 not 1,25,0). */
export function formatCount(value: string | number | null | undefined): string {
  const n = toNumber(value)
  if (n === null) return '—'
  return n.toLocaleString(LOCALE)
}

/** A calendar date/timestamp, formatted with a fixed locale (never the runtime default). */
export function formatDate(value: string | Date | null | undefined): string {
  if (!value) return '—'
  const d = typeof value === 'string' ? new Date(value) : value
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString(LOCALE, { year: 'numeric', month: 'short', day: 'numeric' })
}

export function formatDateTime(value: string | Date | null | undefined): string {
  if (!value) return '—'
  const d = typeof value === 'string' ? new Date(value) : value
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString(LOCALE, { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}
