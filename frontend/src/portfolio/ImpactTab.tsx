import { useState } from 'react'
import { motion } from 'framer-motion'
import { request } from '../lib/api/client'
import { errorMessage } from '../lib/api/portfolio'
import { Card, ErrorBox, Loading } from './ui'

interface Stock { symbol: string; name: string; business: string; gains: string[]; losses: string[]; areas: string[]; direction: 'positive' | 'negative' | 'mixed' | 'neutral'; impact: string; watch: string }
interface Impact { event: string; news_text: string; stocks: Stock[] }

const BADGE = { positive: '▲ Positive', negative: '▼ Negative', mixed: '◆ Mixed', neutral: '● Neutral' }

export function ImpactTab({ id, symbols }: { id: number; symbols: string[] }) {
  const [text, setText] = useState('')
  const [image, setImage] = useState<File | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<Impact | null>(null)

  const run = async () => {
    setBusy(true); setError(null); setResult(null)
    const form = new FormData()
    form.append('text', text)
    form.append('symbols', picked.join(','))
    if (image) form.append('image', image)
    try { setResult(await request<Impact>(`/api/v1/portfolio/portfolios/${id}/news-impact`, { method: 'POST', body: form })) }
    catch (e) { setError(errorMessage(e)) }
    finally { setBusy(false) }
  }

  return (
    <>
      <Card title="What could this news do?">
        <textarea className="pf-textarea" rows={3} value={text} placeholder="e.g. HDFC Bank CEO resigned" onChange={(e) => setText(e.target.value)}
          onPaste={(e) => { const f = Array.from(e.clipboardData.files).find((x) => x.type.startsWith('image/')); if (f) setImage(f) }} />
        <div className="pf-row" style={{ margin: '8px 0' }}>
          <label className="pf-btn sm">Add a picture of the news<input type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => setImage(e.target.files?.[0] ?? null)} /></label>
          {image && <span>{image.name} <button type="button" className="pf-link" onClick={() => setImage(null)}>remove</button></span>}
        </div>
        <div className="pf-range" role="group" aria-label="Which stocks">
          <span className="pf-dim">Check against:</span>
          <button type="button" className={`pf-btn sm ${picked.length === 0 ? 'on' : ''}`} onClick={() => setPicked([])}>Whole portfolio</button>
          {symbols.map((s) => <button type="button" key={s} className={`pf-btn sm ${picked.includes(s) ? 'on' : ''}`} aria-pressed={picked.includes(s)}
            onClick={() => setPicked((old) => (old.includes(s) ? old.filter((x) => x !== s) : [...old, s]))}>{s.replace(/\.(NS|BO)$/, '')}</button>)}
        </div>
        <button type="button" className="pf-btn primary" disabled={busy || (!text.trim() && !image)} onClick={run}>{busy ? 'Reading…' : 'Check impact'}</button>
      </Card>
      {busy && <Loading what="Reading the news and thinking through each business" />}
      {error && <ErrorBox message={error} />}
      {result && (
        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
          {result.stocks.map((s) => (
            <Card key={s.symbol} title={`${s.name} (${s.symbol})`}>
              <p style={{ margin: 0 }}>
                <span className={`pf-verdict ${s.direction}`}>{BADGE[s.direction]}</span>
                {s.areas.map((x) => <span key={x} className="pf-tag" style={{ marginLeft: 6 }}>{x}</span>)}
              </p>
              <p><b>What could happen:</b> {s.impact}</p>
              {s.gains.length > 0 && <><b className="pf-pos">What helps</b><ul>{s.gains.map((c, i) => <li key={i}>{c}</li>)}</ul></>}
              {s.losses.length > 0 && <><b className="pf-neg">What hurts</b><ul>{s.losses.map((c, i) => <li key={i}>{c}</li>)}</ul></>}
              <p><b>How it makes money:</b> {s.business}</p>
              <p className="pf-note">Watch for: {s.watch}</p>
            </Card>
          ))}
          <p className="pf-note">This is AI reasoning about the business, not a price prediction or advice.</p>
        </motion.div>
      )}
    </>
  )
}
