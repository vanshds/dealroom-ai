import { useRef, useState } from 'react'
import { askPortfolio, askVoice, errorMessage, getNews, getScenarios, getTimeline, type Analysis, type ChatReply, type TimelineItem } from '../lib/api/portfolio'
import { fdate, label, money, num, pct, tone } from './format'
import { ScenarioHelp } from './ScenarioHelp'
import { Card, ErrorBox, Gaps, Loading, useAsync } from './ui'

const METHOD_NAMES: Record<string, string> = { bootstrap: 'Bootstrap resampling', monte_carlo: 'Monte Carlo (correlated)', rolling_windows: 'Historical rolling windows' }

export function ScenariosTab({ id, ccy }: { id: number; ccy: string }) {
  const sc = useAsync(() => getScenarios(id), [id])
  const [h, setH] = useState('1Y')
  if (sc.loading) return <Loading what="Running scenario simulations" />
  if (sc.error || !sc.data) return <ErrorBox message={sc.error ?? 'Unavailable'} retry={sc.reload} />
  const d = sc.data
  if (!d.available || !d.horizons) return <><div className="pf-banner">{d.disclaimer}</div><div className="pf-gap"><b>Scenario analysis unavailable</b> — {d.reason}</div></>
  const hz = d.horizons[h]
  return (
    <>
      <div className="pf-ihost"><div className="pf-banner"><b>Model-based estimates, not forecasts.</b> {d.disclaimer}</div><ScenarioHelp /></div>
      <div className="pf-range">{Object.keys(d.horizons).map((k) => <button key={k} className={`pf-btn sm ${h === k ? 'on' : ''}`} onClick={() => setH(k)}>{k}</button>)}</div>
      {hz.notes.map((n, i) => <div key={i} className="pf-gap">{n}</div>)}
      <div className="pf-grid2 pf-ranges">
        {Object.entries(hz.methods).filter(([, m]) => m.bands).map(([name, m]) => (
          <Card key={name} title={METHOD_NAMES[name] ?? name}>
            <RangeChart bands={m.bands!} now={d.portfolio.current_value} ccy={ccy} />
            <table className="pf-table"><tbody>
                {(['bull', 'base', 'bear'] as const).map((k) => (
                  <tr key={k}><td style={{ textTransform: 'capitalize' }}>{k} <span className="pf-dim">({m.bands![k].label})</span></td>
                    <td>{money(m.bands![k].low, ccy)} – {money(m.bands![k].high, ccy)}</td></tr>
                ))}
                <tr><td>Median outcome</td><td>{money(m.percentiles?.p50, ccy)} ({pct(m.median_return, 1, true)})</td></tr>
                <tr><td>Chance of ending below today</td><td>{pct(m.probability_of_loss, 0)}</td></tr>
              </tbody></table>
          </Card>
        ))}
      </div>
      <p className="pf-note">From today’s value {money(d.portfolio.current_value, ccy)} ({fdate(d.portfolio.as_of)}); {d.history_days} days of history; {d.paths.toLocaleString()} simulated paths; drift: {d.drift}. Seeds are fixed, so the same inputs give identical results.</p>
    </>
  )
}

/** Bear, base and bull as bars on one money scale, with a line at today's value. */
function RangeChart({ bands, now, ccy }: { bands: Record<'bull' | 'base' | 'bear', { low: number; high: number }>; now: number; ccy: string }) {
  const lo = Math.min(bands.bear.low, now)
  const span = Math.max(bands.bull.high, now) - lo || 1
  const at = (v: number) => `${((v - lo) / span) * 100}%`
  return (
    <div style={{ margin: '6px 0 12px' }} role="img" aria-label="Range of outcomes chart">
      {(['bull', 'base', 'bear'] as const).map((k) => (
        <div key={k} style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '6px 0' }}>
          <span className="pf-dim" style={{ width: 36, textTransform: 'capitalize' }}>{k}</span>
          <span style={{ position: 'relative', flex: 1, height: 16, background: '#eef4f1', borderRadius: 6 }} title={`${money(bands[k].low, ccy)} – ${money(bands[k].high, ccy)}`}>
            <span style={{ position: 'absolute', top: 0, bottom: 0, left: at(bands[k].low), width: `${((bands[k].high - bands[k].low) / span) * 100}%`, borderRadius: 6, background: k === 'bull' ? '#10b981' : k === 'base' ? '#d97706' : '#d13b5a' }} />
            <span style={{ position: 'absolute', top: -3, bottom: -3, left: at(now), width: 2, background: '#1f2937' }} />
          </span>
        </div>
      ))}
      <div className="pf-dim" style={{ fontSize: 11 }}>Black line = today’s value, {money(now, ccy)}</div>
    </div>
  )
}

const DIM_NAMES: Record<string, string> = { benchmark_relative: 'Benchmark-relative', downside_risk: 'Downside risk', sector_exposure: 'Sector exposure' }

const WEIGHT_KEY = 'pf-score-weights'

/** The user's own weights (percent per dimension) or null for the standard ones. */
function loadWeights(): Record<string, number> | null {
  try { const v = JSON.parse(localStorage.getItem(WEIGHT_KEY) ?? 'null'); return v && typeof v === 'object' ? v : null } catch { return null }
}

export function HealthTab({ a }: { a: Analysis }) {
  const sc = a.scorecard
  const entries = Object.entries(sc.dimensions)
  const standard = Object.fromEntries(entries.map(([k, d]) => [k, Math.round(d.weight * 100)])) as Record<string, number>
  const [custom, setCustom] = useState<Record<string, number> | null>(loadWeights)
  const [editing, setEditing] = useState(false)
  const weights = Object.fromEntries(entries.map(([k]) => [k, Math.max(0, custom?.[k] ?? standard[k])])) as Record<string, number>
  const isCustom = custom !== null && entries.some(([k]) => weights[k] !== standard[k])
  const scored = entries.filter(([, d]) => d.score !== null) as [string, (typeof entries)[number][1] & { score: number }][]
  const usedWeight = scored.reduce((t, [k]) => t + weights[k], 0)
  const overall = scored.length === 0 ? null : usedWeight > 0 ? Math.round(scored.reduce((t, [k, d]) => t + d.score * weights[k], 0) / usedWeight) : sc.overall_score
  const share = (k: string) => { const all = entries.reduce((t, [kk]) => t + weights[kk], 0); return all > 0 ? Math.round((weights[k] / all) * 100) : 0 }
  const setWeight = (k: string, v: number) => { const next = { ...weights, [k]: Math.max(0, Math.min(100, v || 0)) }; setCustom(next); localStorage.setItem(WEIGHT_KEY, JSON.stringify(next)) }
  const reset = () => { setCustom(null); localStorage.removeItem(WEIGHT_KEY) }
  const best = [...scored].sort((x, y) => y[1].score - x[1].score)[0]
  const worst = [...scored].sort((x, y) => x[1].score - y[1].score)[0]
  const color = (s: number | null) => (s === null ? '#c3c8da' : s >= 70 ? 'var(--pf-pos)' : s >= 45 ? 'var(--pf-warn)' : 'var(--pf-neg)')
  const name = (k: string) => DIM_NAMES[k] ?? label(k).replace(/^./, (c) => c.toUpperCase())
  return (
    <>
      <div className="pf-grid2">
        <Card title="Overall portfolio health">
          <div className="pf-row"><div className="pf-score" style={{ color: color(overall) }}>{overall ?? '—'}<span className="pf-dim" style={{ fontSize: 16 }}>/100</span></div>
            <div><div><b>{sc.profile}</b></div><div className="pf-dim">weighted mean of {scored.length} of {entries.length} dimensions · {isCustom ? 'your weights' : 'standard weights'}</div></div></div>
          {best && worst && <p style={{ margin: '10px 0 0' }}>Strongest: <b>{name(best[0])}</b> ({best[1].score}). Weakest: <b>{name(worst[0])}</b> ({worst[1].score}).</p>}
          <p className="pf-note">{sc.weights_note} The profile describes measured characteristics; it is not advice and does not say what to do.</p>
          {Object.entries(sc.excluded).map(([k, r]) => <div key={k} className="pf-gap"><b>{name(k)}</b> excluded from the overall score — {r}</div>)}
        </Card>
        <Card title="Score by dimension">
          <div className="pf-wrow" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
            <span className="pf-dim">{isCustom ? 'Using your weights' : 'Standard weights'}</span>
            <span className="pf-wrow">
              {isCustom && <button type="button" className="pf-btn sm" onClick={reset}>Reset to standard</button>}
              <button type="button" className={`pf-btn sm ${editing ? 'on' : ''}`} onClick={() => setEditing(!editing)}>{editing ? 'Done' : 'Edit weights'}</button>
            </span>
          </div>
          {editing && <p className="pf-note" style={{ marginTop: 0 }}>Type how much each dimension should count (any numbers; they are scaled to 100%). Only the overall score changes. Saved in this browser.</p>}
          {entries.map(([k, d]) => (
            <div key={k} className="pf-dim-row" style={{ cursor: 'default' }}>
              <span>{name(k)} {editing
                ? <span className="pf-wrow" style={{ display: 'inline-flex' }}><input type="number" min={0} max={100} value={weights[k]} aria-label={`${name(k)} weight`} onChange={(e) => setWeight(k, Number(e.target.value))} /><span className="pf-dim">→ {share(k)}%</span></span>
                : <span className="pf-dim">· {share(k)}%</span>}</span>
              <span className="pf-meter"><i style={{ width: `${d.score ?? 0}%`, background: color(d.score) }} /></span>
              <b style={{ textAlign: 'right' }}>{d.score ?? '—'}</b>
            </div>
          ))}
        </Card>
      </div>
      <Card title="Why each score — formula and inputs">
        {entries.map(([k, d]) => (
          <div key={k} className="pf-why">
            <div><b>{name(k)}</b><div style={{ color: color(d.score), fontWeight: 600 }}>{d.score ?? 'Excluded'}</div></div>
            <div>
              <div className="pf-dim">{d.formula}</div>
              <div style={{ marginTop: 4 }}>{Object.entries(d.inputs).map(([ik, iv]) => <span key={ik} style={{ marginRight: 14 }}>{label(ik)}: <code>{typeof iv === 'number' ? num(iv, 3) : String(iv ?? 'unavailable')}</code></span>)}</div>
              {d.score === null && d.reason && <div className="pf-gap">{d.reason}</div>}
            </div>
          </div>
        ))}
      </Card>
      <Gaps gaps={a.data_gaps} />
    </>
  )
}

export function NewsTab({ id }: { id: number }) {
  const news = useAsync(() => getNews(id), [id])
  if (news.loading) return <Loading what="Fetching news and classifying sentiment" />
  if (news.error || !news.data) return <ErrorBox message={news.error ?? 'Unavailable'} retry={news.reload} />
  const n = news.data
  const drivers = n.holdings.filter((h) => h.contribution !== null).sort((x, y) => Math.abs(y.contribution ?? 0) - Math.abs(x.contribution ?? 0))
  return (
    <>
      <div className="pf-banner">News sentiment describes the tone of published headlines only. It is separate from investment performance and does not imply a stock will rise or fall.</div>
      <Card title={`News sentiment — last ${n.lookback_days} days`}>
        <p className="pf-sent-label">Portfolio aggregate (weight-adjusted)</p>
        {n.portfolio_sentiment ? <p style={{ margin: 0 }}><span className={`pf-tag ${n.portfolio_sentiment}`}>{n.portfolio_sentiment.toUpperCase()}</span> mean tone {num(n.portfolio_score)} on a −1 to +1 scale. {n.coverage}.</p>
          : <div className="pf-gap"><b>Unavailable</b> — no recent articles were returned.</div>}
        {drivers.length > 0 && (
          <div className="pf-scroll" style={{ marginTop: 10 }}>
            <table className="pf-table">
              <thead><tr><th>Driver of aggregate tone</th><th>Weight</th><th>Articles</th><th>Positive / Neutral / Negative</th><th>Tone</th><th>Contribution</th></tr></thead>
              <tbody>{drivers.map((h) => (
                <tr key={h.symbol}><td><b>{h.symbol}</b> <span className="pf-dim">{h.name}</span></td><td>{pct(h.weight, 0)}</td><td>{h.count}</td>
                  <td>{h.counts.positive} / {h.counts.neutral} / {h.counts.negative}</td>
                  <td><span className={`pf-tag ${h.sentiment ?? ''}`}>{h.sentiment ?? '—'}</span> {num(h.mean_score)}</td>
                  <td className={tone(h.contribution)}>{num(h.contribution, 3)}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {n.fetch_errors.map((e, i) => <div key={i} className="pf-gap"><b>{e.symbol}</b> {e.provider}: {e.reason}</div>)}
        <p className="pf-note">{n.disclaimer}</p>
      </Card>
      <div className="pf-grid2" style={{ marginTop: 14 }}>
        {n.holdings.map((h) => (
          <Card key={h.symbol} title={`${h.symbol} · ${h.name}`} className="pf-news">
            {h.sentiment && <p className="pf-sent-label" style={{ borderBottom: 0 }}>Headline tone: {h.sentiment} ({h.counts.positive}+ / {h.counts.neutral}○ / {h.counts.negative}−)</p>}
            {h.items.length === 0 && <div className="pf-gap">{h.reason}</div>}
            {h.items.map((i, k) => (
              <div key={k} className="pf-news-item">
                <span className={`pf-tag ${i.sentiment}`}>{i.sentiment}</span> <a href={i.url} target="_blank" rel="noreferrer">{i.headline}</a>
                <div className="pf-dim">{i.source} · {fdate(i.published_at)} · tone by {i.method === 'llm' ? 'AI classifier' : 'word list'}</div>
              </div>
            ))}
          </Card>
        ))}
      </div>
    </>
  )
}

function TLGroup({ title, note, items }: { title: string; note: string; items: TimelineItem[] }) {
  if (!items.length) return null
  return (
    <Card title={title}>
      <p className="pf-note" style={{ marginTop: -4, marginBottom: 12 }}>{note}</p>
      <div className="pf-tl">
        {items.map((i, k) => {
          const url = typeof i.detail?.url === 'string' ? i.detail.url : null
          return (
            <div key={k} className={`pf-tl-item ${i.kind}`}>
              <div className="pf-tl-date">{fdate(i.date)} · {i.kind}</div>
              <div>{url ? <a href={url} target="_blank" rel="noreferrer">{i.title}</a> : i.title}</div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

export function TimelineTab({ id }: { id: number }) {
  const tl = useAsync(() => getTimeline(id), [id])
  if (tl.loading) return <Loading what="Building timeline" />
  if (tl.error || !tl.data) return <ErrorBox message={tl.error ?? 'Unavailable'} retry={tl.reload} />
  const d = tl.data
  const by = (p: string) => d.items.filter((i) => i.phase === p)
  return (
    <>
      <div className="pf-datestrip">
        <div><span>Portfolio created</span><b>{fdate(d.dates.created)}</b></div>
        <div><span>Historical simulation start</span><b>{fdate(d.dates.simulation_start)}</b></div>
        <div><span>{d.mode === 'mock' ? 'Live mock tracking since' : 'Tracking since'}</span><b>{fdate(d.dates.tracking_start)}</b></div>
      </div>
      <TLGroup title="Portfolio record" note={`What happened to the portfolio itself, from creation on ${fdate(d.dates.created)}.`} items={by('tracking')} />
      <TLGroup title="Historical simulation" note={`Reconstructed from actual prices starting ${fdate(d.dates.simulation_start)} — these events did not happen to a live portfolio.`} items={by('simulation')} />
      <TLGroup title="Recent news events" note="Latest cached headlines for the holdings (tone only; see the News tab)." items={by('news')} />
    </>
  )
}

interface Msg { role: 'user' | 'ai'; text: string; reply?: ChatReply; meta?: string }

function Structured({ reply }: { reply: ChatReply }) {
  const s = reply.sections
  if (!s) return null
  return (
    <div className="pf-struct">
      {s.key_numbers.length > 0 && <><h4>Key numbers</h4>{s.key_numbers.map((k, i) => <div key={i} className="kv"><span>{k.label}</span><b>{k.value}</b></div>)}</>}
      {s.why.length > 0 && <><h4>Why</h4><ul>{s.why.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
      {s.limitations.length > 0 && <><h4>Risks / limitations</h4><ul>{s.limitations.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
      {s.sources.length > 0 && <><h4>Source metrics</h4><div className="pf-dim">{s.sources.join(' · ')}</div></>}
    </div>
  )
}

export function ChatTab({ id }: { id: number }) {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [rec, setRec] = useState(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const examples = ['Why did my portfolio fall in 2022?', 'What are my biggest risks?', 'Which holding contributes most to return?', 'How concentrated is my portfolio?', 'How did my portfolio do versus the benchmark?']

  const show = (reply: ChatReply, transcript?: string) => {
    setMsgs((m) => [...m, ...(transcript ? [{ role: 'user' as const, text: `Voice: ${transcript}` }] : []), { role: 'ai', text: reply.answer, reply }])
  }
  const send = async (q: string) => {
    if (!q.trim() || busy) return
    setMsgs((m) => [...m, { role: 'user', text: q }]); setText(''); setBusy(true)
    try { show(await askPortfolio(q, [id])) } catch (e) { setMsgs((m) => [...m, { role: 'ai', text: errorMessage(e), meta: 'ERROR' }]) } finally { setBusy(false) }
  }
  const toggleMic = async () => {
    if (rec) { recorder.current?.stop(); return }
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') { setMsgs((m) => [...m, { role: 'ai', text: 'Voice input is not supported by this browser.', meta: 'UNAVAILABLE' }]); return }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const r = new MediaRecorder(stream)
      chunks.current = []
      r.ondataavailable = (e) => chunks.current.push(e.data)
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop()); setRec(false); setBusy(true)
        try { const reply = await askVoice(new Blob(chunks.current, { type: r.mimeType || 'audio/webm' }), [id]); show(reply, reply.transcript) } catch (e) { setMsgs((m) => [...m, { role: 'ai', text: errorMessage(e), meta: 'VOICE ERROR' }]) } finally { setBusy(false) }
      }
      recorder.current = r; r.start(); setRec(true)
    } catch { setMsgs((m) => [...m, { role: 'ai', text: 'Microphone access was denied or is unavailable.', meta: 'UNAVAILABLE' }]) }
  }
  return (
    <Card title="Portfolio AI chat — explains computed engine outputs only">
      <div className="pf-chips">{examples.map((e) => <button key={e} className="pf-chip" onClick={() => send(e)}>{e}</button>)}</div>
      <div className="pf-chat">
        {msgs.length === 0 && <div className="pf-dim">Ask a question or use Voice. The assistant explains numbers the analytics engine computed; it never calculates metrics itself and says so when something is unavailable.</div>}
        {msgs.map((m, i) => (
          <div key={i} className={`pf-msg ${m.role}`}>
            {m.role === 'ai' && m.reply && <div className="pf-dim" style={{ fontSize: 10, letterSpacing: '.12em', marginBottom: 4 }}>ANSWER{m.reply.method === 'llm' ? ' · AI EXPLANATION OF COMPUTED FIGURES' : ' · COMPUTED'}{m.reply.state !== 'COMPLETED' && <span className="pf-state">{m.reply.state}</span>}</div>}
            {m.text}
            {m.reply && <Structured reply={m.reply} />}
            {m.reply?.note && <small>{m.reply.note}</small>}
            {m.meta && <small>{m.meta}</small>}
          </div>
        ))}
        {busy && <div className="pf-msg ai pf-dim">Working…</div>}
      </div>
      <div className="pf-row">
        <input className="pf-input" style={{ flex: 1 }} placeholder="Ask about this portfolio…" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && send(text)} />
        <button className={`pf-btn pf-mic ${rec ? 'rec' : ''}`} onClick={toggleMic} disabled={busy && !rec}>{rec ? '■ Stop' : 'Voice'}</button>
        <button className="pf-btn primary" disabled={busy || !text.trim()} onClick={() => send(text)}>Send</button>
      </div>
      <p className="pf-note">Informational analysis only — not financial advice.</p>
    </Card>
  )
}
