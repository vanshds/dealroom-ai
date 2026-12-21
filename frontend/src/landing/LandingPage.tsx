import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  DEALS_TAPE, ENTRY_CONFIG, GATEWAY_ITEMS, PORTFOLIO_ITEMS, type EntryTarget, INDICES, MARKET_CAPS, MULTIPLES, SCREEN_ROWS, SECTORS, SNAPSHOT, TICKER_TAPE, seededSeries,
} from './data'
import { EntryTransition, type EntryPhase } from './EntryTransition'
import { HeroBackground } from './HeroBackground'
import { useDemoMarket } from './motion'
import { Change, DemoTag, Sparkline } from './parts'
import './landing.css'

/*
 * Public entry page. Deliberately static: no links, no data fetching, no secondary actions.
 * The ONLY interactive element is "ENTER DEALROOM AI" (top-right button and the gateway panel - both start the
 * same cinematic transition into the existing /deal-room route). All figures here are demo data.
 */

const STAGE_MS = 680
const COLLAPSE_MS = 1150

const NAV = ['MARKETS', 'EQUITIES', 'COMPANIES', 'SCREENERS', 'RESEARCH', 'DEALS', 'INTELLIGENCE']

export function LandingPage() {
  const navigate = useNavigate()
  const rootRef = useRef<HTMLDivElement>(null)
  const gatewayRefs = useRef<Record<EntryTarget, HTMLButtonElement | null>>({ dealroom: null, portfolio: null })
  const [target, setTarget] = useState<EntryTarget>('dealroom')
  const timers = useRef<number[]>([])
  const [phase, setPhase] = useState<EntryPhase>('idle')
  const [stage, setStage] = useState(0)
  const [origin, setOrigin] = useState({ x: 0, y: 0 })

  useEffect(() => {
    document.title = 'DealRoom — Financial Intelligence'
  }, [])

  const market = useDemoMarket()
  const snapshotSparks = useMemo(() => SNAPSHOT.rows.map((r) => seededSeries(r.seed, 30, r.delta >= 0 ? 0.004 : -0.003, 0.02)), [])

  const clearTimers = () => {
    timers.current.forEach((t) => window.clearTimeout(t))
    timers.current = []
  }
  useEffect(() => clearTimers, [])

  const go = useCallback(() => {
    const route = ENTRY_CONFIG[target].route
    clearTimers()
    document.body.style.overflow = ''
    try {
      sessionStorage.setItem('dealroom:entered', '1')
    } catch {
      /* cosmetic only */
    }
    navigate(route)
  }, [navigate, target])

  const enter = useCallback((chosen: EntryTarget) => {
    if (phase !== 'idle') return
    setTarget(chosen)
    const ENTRY_STAGES = ENTRY_CONFIG[chosen].stages
    const goChosen = () => {
      clearTimers()
      document.body.style.overflow = ''
      navigate(ENTRY_CONFIG[chosen].route)
    }
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const later = (fn: () => void, ms: number) => timers.current.push(window.setTimeout(fn, ms))
    document.body.style.overflow = 'hidden'

    // The static terminal converges on the gateway that was chosen.
    const g = gatewayRefs.current[chosen]?.getBoundingClientRect()
    const gx = g ? g.left + g.width / 2 : window.innerWidth / 2
    const gy = g ? g.top + g.height / 2 : window.innerHeight / 2
    setOrigin({ x: gx, y: gy })

    if (reduced) {
      setPhase('stages')
      setStage(ENTRY_STAGES.length - 1)
      later(goChosen, 700)
      return
    }

    rootRef.current?.querySelectorAll<HTMLElement>('.lp-pull').forEach((el, i) => {
      const r = el.getBoundingClientRect()
      el.style.setProperty('--pull-x', `${gx - (r.left + r.width / 2)}px`)
      el.style.setProperty('--pull-y', `${gy - (r.top + r.height / 2)}px`)
      el.style.setProperty('--pull-delay', `${(i % 6) * 45}ms`)
    })
    setPhase('collapsing')
    ENTRY_STAGES.forEach((_, i) =>
      later(() => {
        setPhase('stages')
        setStage(i)
      }, COLLAPSE_MS + i * STAGE_MS),
    )
    const lastAt = COLLAPSE_MS + (ENTRY_STAGES.length - 1) * STAGE_MS
    later(() => setPhase('handoff'), lastAt + 950)
    later(goChosen, lastAt + 1500)
  }, [phase, navigate])

  useEffect(() => {
    if (phase === 'idle') return
    const onKey = (e: KeyboardEvent) => (e.key === 'Escape' || e.key === 'Enter') && go()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [phase, go])

  const rootClass = ['lp-root', phase !== 'idle' ? `lp-entering lp-phase-${phase}` : ''].join(' ')

  return (
    <div ref={rootRef} className={rootClass}>
      <div className="lp-pull lp-pull-bg"><HeroBackground /></div>

      {/* ───────── top navigation: static labels, one action ───────── */}
      <header className="lp-nav lp-fade-out">
        <div className="lp-brand" aria-label="DealRoom">
          <span className="lp-brand-mark" aria-hidden="true" />
          <span>
            <span className="lp-brand-name">DEALROOM</span>
            <span className="lp-brand-sub">FINANCIAL INTELLIGENCE PLATFORM</span>
          </span>
        </div>
        <div className="lp-nav-labels" aria-hidden="true">
          {NAV.map((n) => <span key={n}>{n}</span>)}
        </div>
        <div className="lp-nav-ctas">
          <button type="button" className="lp-nav-cta" onClick={() => enter('portfolio')}>PORTFOLIO AI <span aria-hidden="true">→</span></button>
          <button type="button" className="lp-nav-cta" onClick={() => enter('dealroom')}>ENTER DEALROOM AI <span aria-hidden="true">→</span></button>
        </div>
      </header>

      <main className="lp-stage">
        {/* index strip */}
        <div className="lp-pull lp-indexbar" aria-hidden="true">
          <DemoTag>DEMO DATA · STATIC</DemoTag>
          {INDICES.map((i, n) => {
            const m = market.indices[n]
            return (
              <div key={i.name} className="lp-index">
                <span className="lp-index-name">{i.name}</span>
                <span key={m.tick} className={`lp-mono lp-index-level ${m.tick ? (m.dir > 0 ? 'lp-flash-up' : 'lp-flash-down') : ''}`}>{m.level.toLocaleString('en-US', { minimumFractionDigits: i.decimals, maximumFractionDigits: i.decimals })}</span>
                <Change value={m.change} />
              </div>
            )
          })}
          <span className="lp-stamp lp-mono">SIMULATED MOTION · SAMPLE DATA</span>
        </div>

        {/* hero copy */}
        <section className="lp-copy lp-fade-out">
          <div className="lp-wordmark">DEALROOM</div>
          <div className="lp-tagline"><span>FINANCIAL INTELLIGENCE</span><span>FOR THE MODERN DEALMAKER</span></div>
          <h1 className="lp-h1">
            <span>SEE THE MARKET.</span>
            <span>UNDERSTAND THE COMPANY.</span>
            <span className="lp-h1-accent">BUILD THE DEAL.</span>
          </h1>
          <p className="lp-sub">Market intelligence, company analysis, valuation and M&amp;A intelligence — in one financial workspace.</p>
        </section>

        {/* terminal composition (static, decorative) */}
        <div className="lp-composition" aria-hidden="true">
          <aside className="lp-pull lp-panel lp-p-multiples">
            <h3>VALUATION MULTIPLES <DemoTag /></h3>
            <table className="lp-table">
              <thead><tr><th>SECTOR</th><th>EV/EBITDA</th><th>P/E</th><th>EV/REV</th></tr></thead>
              <tbody>
                {MULTIPLES.map((m) => (
                  <tr key={m.sector}>
                    <td>{m.sector}</td>
                    <td>{m.evEbitda ? `${m.evEbitda.toFixed(1)}x` : '—'}</td>
                    <td>{m.pe.toFixed(1)}x</td>
                    <td>{m.evRevenue ? `${m.evRevenue.toFixed(1)}x` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </aside>

          <aside className="lp-pull lp-panel lp-p-sectors">
            <h3>SECTOR PERFORMANCE <DemoTag /></h3>
            <div className="lp-heat">
              {SECTORS.map((s) => (
                <div key={s.name} className={`lp-heat-cell ${s.change >= 0 ? 'is-up' : 'is-down'}`} style={{ '--i': Math.min(Math.abs(s.change) / 1.5, 1) } as React.CSSProperties}>
                  <span>{s.name.replace('Information Technology', 'Info Tech').replace('Communication Services', 'Comm Svcs').replace('Consumer Discretionary', 'Cons Disc')}</span>
                  <b className="lp-mono">{s.change >= 0 ? '+' : '−'}{Math.abs(s.change).toFixed(2)}%</b>
                </div>
              ))}
            </div>
          </aside>

          <aside className="lp-pull lp-panel lp-p-snapshot">
            <h3>{SNAPSHOT.company} <DemoTag /></h3>
            {SNAPSHOT.rows.map((r, i) => (
              <div key={r.label} className="lp-snap-row">
                <span className="lp-snap-label">{r.label}</span>
                <Sparkline points={snapshotSparks[i]} positive={r.delta >= 0} width={70} height={20} />
                <span className="lp-mono lp-snap-value">{r.value}</span>
                <Change value={r.delta} digits={1} />
              </div>
            ))}
          </aside>

          <aside className="lp-pull lp-panel lp-p-caps">
            <h3>MARKET CAP <DemoTag /></h3>
            {MARKET_CAPS.map((m) => (
              <div key={m.symbol} className="lp-cap-row">
                <span className="lp-mono">{m.symbol}</span>
                <span className="lp-cap-track"><i style={{ width: `${m.width}%` }} /></span>
                <span className="lp-mono">{m.cap}</span>
              </div>
            ))}
          </aside>

          <aside className="lp-pull lp-panel lp-p-screen">
            <h3>EQUITY SCREEN <DemoTag /></h3>
            <table className="lp-table">
              <thead><tr><th>TICKER</th><th>LAST</th><th>CHG</th><th>MKT CAP</th><th>EV/EBITDA</th></tr></thead>
              <tbody>
                {SCREEN_ROWS.slice(0, 5).map((r) => (
                  <tr key={r.symbol}>
                    <td>{r.symbol}</td>
                    <td>{r.price.toFixed(2)}</td>
                    <td><Change value={r.change} /></td>
                    <td>{r.cap}</td>
                    <td>{r.evEbitda ? `${r.evEbitda.toFixed(1)}x` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </aside>

          <aside className="lp-pull lp-panel lp-p-deals">
            <h3>M&amp;A TAPE <DemoTag /></h3>
            {DEALS_TAPE.map((d) => (
              <div key={d.project} className="lp-deal-row">
                <span>{d.project}</span><span className="lp-faint">{d.sector}</span><span className="lp-mono">{d.value}</span><span className="lp-faint">{d.status}</span>
              </div>
            ))}
          </aside>

        </div>

        {/* the gateways: two entry actions */}
        <div className="lp-pull lp-gateway-slot">
          <button ref={(el) => { gatewayRefs.current.dealroom = el }} type="button" className="lp-gateway" onClick={() => enter('dealroom')} aria-label="Enter DealRoom AI">
            <span className="lp-gateway-head">
              <span className="lp-gateway-title">DEALROOM AI</span>
              <span className="lp-gateway-badge">PRIVATE WORKSPACE</span>
            </span>
            <span className="lp-gateway-sub">THE ANALYST'S DEAL WORKSPACE</span>
            <span className="lp-gateway-inline">{GATEWAY_ITEMS.join('  ·  ')}</span>
            <span className="lp-gateway-foot">
              <span className="lp-gateway-rule" />
              <span className="lp-gateway-enter">ENTER <b aria-hidden="true">→</b></span>
            </span>
          </button>
          <button ref={(el) => { gatewayRefs.current.portfolio = el }} type="button" className="lp-gateway lp-gateway-alt" onClick={() => enter('portfolio')} aria-label="Enter Portfolio AI">
            <span className="lp-gateway-head">
              <span className="lp-gateway-title">PORTFOLIO AI</span>
              <span className="lp-gateway-badge">PORTFOLIO ANALYTICS</span>
            </span>
            <span className="lp-gateway-sub">SIMULATE · MEASURE · COMPARE</span>
            <span className="lp-gateway-inline">{PORTFOLIO_ITEMS.join('  ·  ')}</span>
            <span className="lp-gateway-foot">
              <span className="lp-gateway-rule" />
              <span className="lp-gateway-enter">ENTER <b aria-hidden="true">→</b></span>
            </span>
          </button>
        </div>

        <div className="lp-pull lp-tape" aria-hidden="true">
          <div className="lp-tape-track">
            {[0, 1].map((copy) => TICKER_TAPE.map((q, n) => {
              const m = market.tape[n]
              return (
                <span key={`${copy}-${q.symbol}`}><b>{q.symbol}</b> <span key={m.tick} className={`lp-mono ${m.tick ? (m.dir > 0 ? 'lp-flash-up' : 'lp-flash-down') : ''}`}>{m.level.toFixed(2)}</span> <Change value={m.change} /></span>
              )
            }))}
          </div>
        </div>
        <div className="lp-note lp-fade-out">All market figures, companies and deal names on this page are demonstration data. Not live. Not investment advice.</div>
      </main>

      <EntryTransition phase={phase} stage={stage} origin={origin} onSkip={go} target={target} />
    </div>
  )
}
