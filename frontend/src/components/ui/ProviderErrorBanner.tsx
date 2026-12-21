export function summarizeProviderError(error: string | null): string | null {
  if (!error) return null
  if (/429|RESOURCE_EXHAUSTED|quota/i.test(error)) return 'provider quota exhausted'
  if (/503|504|UNAVAILABLE|timeout/i.test(error)) return 'provider temporarily unavailable'
  return error.split('{')[0].trim().slice(0, 120) || null
}

export function ProviderErrorBanner({ error }: { error: string | null }) {
  const reason = summarizeProviderError(error)
  return (
    <p className="error-message">
      AI commentary could not be generated{reason ? ` (${reason})` : ''} — typically a provider quota or availability issue.
      Figures shown are still computed by the backend; sections that need the AI are "not generated", which is different
      from "no findings". Try again later.
    </p>
  )
}
