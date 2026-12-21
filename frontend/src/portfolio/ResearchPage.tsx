import { Fincrux } from './Fincrux'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { getResearch, getResearchAi, getResearchChanged, researchPdfUrl, type Dossier, type PeerRow, type RMetric, type ResearchAi, type ResearchChanged } from '../lib/api/portfolioResearch'
import { searchSecurities, type SecurityHit, errorMessage } from '../lib/api/portfolio'
import { ColumnChart, LineChart } from './charts'
import { fdate, money, num, pct, PALETTE, tone } from './format'
import { Card, ErrorBox, Loading, useAsync } from './ui'
import { DocumentAnalysis } from './ResearchDocument'

const SECTIONS = ['Investment Snapshot', 'Business Overview', 'Industry & Competition', 'Financial Performance', 'Growth & Profitability', 'Cash Flow', 'Balance Sheet & Capital Structure', 'Valuation',
  'Peer Comparison', 'Historical Price Performance', 'Risks', 'Catalysts', 'News & Recent Developments', 'Earnings & Events', 'Bull / Base / Bear Scenarios', 'AI Equity Research', 'Sources & Data Gaps']
const slug = (s: string) => s.toLowerCase().replace(/[^a-z]+/g, '-')

function Basis({ b }: { b: string }) {
  return <span className={`pf-basis pf-basis-${b === 'DERIVED' ? 'calculated' : b.toLowerCase()}`}>{b === 'UNAVAILABLE' ? 'Unavailable' : b === 'DERIVED' ? 'Derived' : b === 'OBSERVED' ? 'Observed' : b}</span>
}

function Section({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return <section id={slug(title)} className="pf-rsection"><h2><span>{n}</span> {title}</h2>{children}</section>
}

export function ResearchHome() {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SecurityHit[]>([])
  const [err, setErr] = useState<string | null>(null)
  const navigate = useNavigate()
  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return }
    const t = window.setTimeout(() => { searchSecurities(q.trim()).then((r) => { setHits(r.results); setErr(null) }).catch((e) => setErr(errorMessage(e))) }, 300)
    return () => window.clearTimeout(t)
  }, [q])
  return (
    <>
      <h1 className="pf-h1">Equity research</h1>
      <p className="pf-sub">Institutional-style research on any US or Indian listed company: financials, quality, valuation, peers, risks, catalysts, news, scenarios and a downloadable report. No target prices, no buy/sell ratings.</p>
      <Card title="Find a company">
        <input className="pf-input" placeholder="Search by name or ticker — e.g. Apple, MSFT, RELIANCE, TCS" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
        {err && <div className="pf-note pf-neg">{err}</div>}
        {hits.map((h) => (
          <div key={h.symbol} className="pf-hit" style={{ cursor: 'default' }}>
            <span><b>{h.symbol}</b> {h.name} <span className="pf-dim">{h.exchange ?? ''} · {h.currency}{h.sector ? ` · ${h.sector}` : ''}</span></span>
            <button className="pf-btn sm primary" onClick={() => navigate(`/portfolio/research/${encodeURIComponent(h.symbol)}`)}>EQUITY RESEARCH</button>
          </div>
        ))}
      </Card>
    </>
  )
}

const cellMoney = (v: number | null, ccy: string) => (v === null ? 'n/a' : money(v, ccy))

/** Where to read filings and other people's research. Links only: nothing is copied into the app. */
function reportLinks(symbol: string): [string, string, string][] {
  const base = symbol.replace(/\.(NS|BO)$/i, '')
  const code = encodeURIComponent(base)
  if (/\.(NS|BO)$/i.test(symbol)) {
    return [
      ['Screener.in', `https://www.screener.in/company/${code}/consolidated/`, 'Long financial history and annual reports'],
      ['NSE filings', `https://www.nseindia.com/get-quotes/equity?symbol=${code}`, 'Official announcements from the exchange'],
      ['Trendlyne annual reports', 'https://trendlyne.com/annual-reports/', 'Search for the company there; some broker research is paid'],
      ['BSE research reports', 'https://beta.bseindia.com/investors/Research.aspx', 'Free reports, mainly on smaller companies'],
    ]
  }
  if (symbol.includes('.')) return []
  return [
    ['SEC annual reports (10-K)', `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${code}&type=10-K`, 'Official filings'],
    ['SEC quarterly reports (10-Q)', `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${code}&type=10-Q`, 'Official filings'],
  ]
}

function FinTable({ d, keys }: { d: Dossier; keys: string[] }) {
  const ccy = d.header.currency
  const periods = d.financials.periods
  const rows = d.financials.rows.filter((r) => keys.includes(r.key))
  const shown = periods.slice(-8)
  const off = periods.length - shown.length
  if (!rows.length) return <div className="pf-gap"><b>Unavailable</b> — no financial statements could be retrieved for this security.</div>
  return (
    <div className="pf-scroll"><table className="pf-table">
      <thead><tr><th>Fiscal year end</th>{shown.map((p) => <th key={p}>{p.slice(0, 7)}</th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.key}><td>{r.label}</td>{r.values.slice(off).map((v, i) => (
          <td key={i} className={r.unit === 'pct' ? tone(v) : ''} title={r.basis[off + i]}>{v === null ? <span className="pf-dim">n/a</span> : r.unit === 'pct' ? pct(v, 1) : r.unit === 'per_share' ? num(v) : cellMoney(v, ccy)}{r.basis[off + i] === 'DERIVED' && <sup className="pf-dim">d</sup>}</td>))}</tr>
      ))}</tbody>
    </table><p className="pf-note">n/a = not reported by the source (never shown as zero). <sup>d</sup> = derived from reported figures.</p></div>
  )
}

function series(d: Dossier, key: string) { return d.financials.rows.find((r) => r.key === key)?.values ?? [] }

function MetricRow({ label, m, f }: { label: string; m: RMetric | string | undefined; f: (v: number) => string }) {
  if (!m || typeof m === 'string') return null
  return (
    <tr><td>{label}</td><td>{m.value === null ? <span className="pf-dim" title={m.reason ?? ''}>Unavailable</span> : f(m.value)}</td><td><Basis b={m.basis} /></td>
      <td style={{ textAlign: 'left', whiteSpace: 'normal' }} className="pf-dim">{m.value === null ? m.reason : m.formula}</td></tr>
  )
}

function PriceSection({ d }: { d: Dossier }) {
  const [range, setRange] = useState('MAX')
  const s = d.price.series
  const days: Record<string, number> = { '1M': 31, '3M': 92, '6M': 183, '1Y': 366, '3Y': 1096, '5Y': 1827 }
  const from = useMemo(() => {
    if (range === 'MAX') return 0
    const cutoff = new Date(s.dates[s.dates.length - 1]).getTime() - days[range] * 86400000
    return Math.max(0, s.dates.findIndex((x) => new Date(x).getTime() >= cutoff))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [range, s])
  const rebase = (v: number[] | null) => (v ? v.slice(from).map((x) => (x / v[from]) * 100) : null)
  const stock = rebase(s.total_return_index)!
  // the benchmark may start later than the stock: join it to the stock's value on its first day instead of restarting at 100
  const bench = useMemo(() => {
    const v = s.benchmark_index
    if (!v) return null
    const part = v.slice(from)
    const first = part.findIndex((x) => x != null)
    if (first < 0) return null
    const anchor = first === 0 ? 100 : (stock[first] as number)
    return part.map((x) => (x == null ? null : (x / (part[first] as number)) * anchor))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s, from])
  const lines = [{ name: `${d.header.ticker} (total return)`, values: stock, color: PALETTE[0] }, ...(bench ? [{ name: `${d.price.benchmark} (price)`, values: bench, color: PALETTE[1] }] : [])]
  return (
    <>
      <div className="pf-range">{['1M', '3M', '6M', '1Y', '3Y', '5Y', 'MAX'].map((r) => <button key={r} className={`pf-btn sm ${range === r ? 'on' : ''}`} disabled={d.price.ranges[r]?.available === false} title={d.price.ranges[r]?.reason ?? ''} onClick={() => setRange(r)}>{r}</button>)}</div>
      <LineChart dates={s.dates.slice(from)} series={lines} format={(v) => v.toFixed(0)} baseline={100} log={Math.max(...stock) / Math.min(...stock) > 4} />
      <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Range</th><th>Price return</th><th>Total return</th><th>{d.price.benchmark}</th></tr></thead>
        <tbody>{Object.entries(d.price.ranges).map(([k, r]) => <tr key={k}><td>{k}</td>{r.available ? <><td className={tone(r.price_return)}>{pct(r.price_return, 1, true)}</td><td className={tone(r.total_return)}>{pct(r.total_return, 1, true)}</td><td className={tone(r.benchmark_return ?? null)}>{pct(r.benchmark_return, 1, true)}</td></> : <td colSpan={3} className="pf-dim">{r.reason}</td>}</tr>)}</tbody></table></div>
      <p className="pf-note">1-year volatility {pct(d.price.volatility_1y.value, 1)} · maximum historical drawdown {pct(d.price.max_drawdown.value, 1)}{d.price.max_drawdown.peak_date ? ` (${fdate(d.price.max_drawdown.peak_date)} → ${fdate(d.price.max_drawdown.trough_date)})` : ''}. Rebased to 100 at the start of the selected range{Math.max(...stock) / Math.min(...stock) > 4 ? ' and drawn on a log scale (equal steps are equal percentage moves)' : ''}.</p>
    </>
  )
}

function PeerTable({ d }: { d: Dossier }) {
  const stats = d.valuation.peer_statistics
  const col = (p: PeerRow, k: keyof PeerRow, f: (v: number) => string) => { const v = p[k]; return <td>{typeof v === 'number' ? f(v) : <span className="pf-dim">n/a</span>}</td> }
  if (!d.peers.available) return <div className="pf-gap"><b>Unavailable</b> — {d.peers.reason}</div>
  return (
    <div className="pf-scroll"><table className="pf-table pf-peers">
      <thead><tr><th>Company</th><th>Market cap</th><th>Size vs target</th><th>Rev. growth</th><th>Op. margin</th><th>ROE</th><th>P/E</th><th>EV/EBITDA</th><th>EV/Rev</th><th>Debt/Equity</th></tr></thead>
      <tbody>
        {d.peers.peers.map((p) => (
          <tr key={p.symbol}><td><b>{p.symbol}</b> <span className="pf-dim">{p.name ?? ''}</span></td>{col(p, 'market_cap', (v) => money(v * 1e6, d.header.currency))}{col(p, 'size_vs_target', (v) => `${v.toFixed(2)}x`)}
            {col(p, 'revenue_growth', (v) => pct(v, 1))}{col(p, 'operating_margin', (v) => pct(v, 1))}{col(p, 'roe', (v) => pct(v, 0))}{col(p, 'pe', (v) => v.toFixed(1))}{col(p, 'ev_ebitda', (v) => v.toFixed(1))}{col(p, 'ev_revenue', (v) => v.toFixed(1))}{col(p, 'debt_to_equity', (v) => v.toFixed(2))}</tr>
        ))}
        <tr style={{ fontWeight: 600 }}><td>Peer median</td><td /><td /><td /><td>{stats.operating_margin ? pct(stats.operating_margin.median, 1) : '—'}</td><td>{stats.roe ? pct(stats.roe.median, 0) : '—'}</td><td>{stats.pe ? stats.pe.median.toFixed(1) : '—'}</td><td>{stats.ev_ebitda ? stats.ev_ebitda.median.toFixed(1) : '—'}</td><td>{stats.ev_revenue ? stats.ev_revenue.median.toFixed(1) : '—'}</td><td /></tr>
      </tbody>
    </table><p className="pf-note">{d.peers.selection}</p></div>
  )
}

function AiResearch({ symbol }: { symbol: string }) {
  const ai = useAsync<ResearchAi>(() => getResearchAi(symbol), [symbol])
  const changed = useAsync<ResearchChanged>(() => getResearchChanged(symbol), [symbol])
  const s = ai.data?.summary.sections
  return (
    <>
      {ai.loading && <Loading what="Preparing the research summary" />}
      {ai.error && <ErrorBox message={ai.error} retry={ai.reload} />}
      {ai.data && s && (
        <div className="pf-grid2">
          <Card title="Key facts"><ul className="pf-ul">{s.key_facts.map((f, i) => <li key={i}>{f.text}</li>)}</ul></Card>
          <Card title="Key debates">{s.key_debates.map((x, i) => <div key={i} style={{ marginBottom: 8 }}><b>{x.question}</b><div>{x.evidence}</div><div className="pf-dim" style={{ fontSize: 12 }}>Limit: {x.gap}</div></div>)}</Card>
          <Card title="Key risks">{s.key_risks.length ? s.key_risks.map((r, i) => <div key={i} style={{ marginBottom: 6 }}><span className="pf-tag">{r.category}</span> {r.risk}</div>) : <div className="pf-dim">None derived.</div>}</Card>
          <Card title="Key catalysts (to watch — not guaranteed)">{s.key_catalysts.length ? s.key_catalysts.map((c, i) => <div key={i} style={{ marginBottom: 6 }}><b>{c.title}</b><div className="pf-dim">{c.evidence}</div></div>) : <div className="pf-dim">None derived.</div>}</Card>
          <Card title="Valuation context"><ul className="pf-ul">{s.valuation_context.map((t, i) => <li key={i}>{t}</li>)}</ul></Card>
          <Card title="What would change the view"><ul className="pf-ul">{s.what_would_change_the_view.map((t, i) => <li key={i}>{t}</li>)}</ul></Card>
        </div>
      )}
      {ai.data && (
        <Card title="AI narrative (organises the computed sections above)">
          {ai.data.summary.ai.state === 'COMPLETED' && ai.data.summary.ai.text ? <p style={{ margin: 0 }}>{ai.data.summary.ai.text}</p> : <div className="pf-gap"><b>{ai.data.summary.ai.state}</b> — {ai.data.summary.ai.note ?? 'No AI narrative was generated; the deterministic sections above contain the full analysis.'}</div>}
          <p className="pf-note">Any statement containing a figure that is not in the computed data is rejected automatically. No buy/sell view or target price is produced.</p>
        </Card>
      )}
      {changed.loading && <Loading what="Summarising what changed recently" />}
      {changed.data && (
        <Card title="What changed? (from retrieved evidence)">
          {changed.data.what_changed.ai.state === 'COMPLETED' && changed.data.what_changed.ai.text && <p><span className="pf-tag">AI SUMMARY OF THE HEADLINES BELOW</span><br />{changed.data.what_changed.ai.text}</p>}
          <ul className="pf-ul">{changed.data.what_changed.deterministic.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </Card>
      )}
    </>
  )
}

export function ResearchPage() {
  const { symbol = '' } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const dossier = useAsync<Dossier>(() => getResearch(symbol), [symbol])
  const returnTo = params.get('return')
  const topRef = useRef<HTMLDivElement>(null)
  useEffect(() => { document.title = `${symbol} — Equity Research · DealRoom` }, [symbol])
  if (dossier.loading) return <Loading what={`Building the equity research dossier for ${symbol} (first run downloads filings, prices and news and can take up to a minute)`} />
  if (dossier.error || !dossier.data) return <><ErrorBox message={dossier.error ?? 'Unavailable'} retry={dossier.reload} /><Link to="/portfolio/research" className="pf-btn">← Search again</Link></>
  const d = dossier.data
  const h = d.header
  const ccy = h.currency
  const periods = d.financials.periods
  const labels = periods.map((p) => p.slice(0, 4))
  const q = d.quality
  const qm = (k: string) => q[k] as RMetric | undefined
  const addToPortfolio = () => {
    const target = returnTo && returnTo.startsWith('/portfolio') ? returnTo : '/portfolio/new'
    const sep = target.includes('?') ? '&' : '?'
    navigate(`${target}${sep}add=${encodeURIComponent(d.symbol)}&addName=${encodeURIComponent(h.company)}`)
  }
  return (
    <div ref={topRef}>
      <div className="pf-research-bar">
        <div>
          <div className="pf-dim" style={{ fontSize: 10.5, letterSpacing: '.14em' }}>EQUITY RESEARCH · DATA AS OF {fdate(h.data_as_of.price)} · FINANCIALS FY {fdate(h.data_as_of.financials)}</div>
          <h1 className="pf-h1" style={{ margin: 0 }}>{h.company} <span className="pf-dim">{h.ticker}</span></h1>
        </div>
        <div className="pf-row">
          <a className="pf-btn" href={researchPdfUrl(d.symbol)}>DOWNLOAD EQUITY RESEARCH REPORT</a>
          <button className="pf-btn primary" onClick={addToPortfolio}>ADD TO PORTFOLIO</button>
          <button className="pf-btn" onClick={() => (returnTo ? navigate(returnTo) : navigate('/portfolio/research'))}>← Back</button>
        </div>
      </div>
      <div className="pf-kpis">
        {([['Price', money(h.price.value, ccy, false), fdate(h.price_date)], ['Market cap', money(h.market_cap.value, ccy), h.market_cap.basis.toLowerCase()], ['Enterprise value', money(h.enterprise_value.value, ccy), h.enterprise_value.basis.toLowerCase()],
          ['52-week high / low', `${num(h.high_52w.value)} / ${num(h.low_52w.value)}`, 'closing prices'], ['Beta', num(h.beta.value), h.beta.basis.toLowerCase()], ['Sector', h.sector ?? 'n/a', h.industry ?? ''], ['Exchange', h.exchange ?? 'n/a', ccy], ['Latest fiscal year', fdate(h.data_as_of.financials), 'annual statements']] as [string, string, string][]).map(([l, v, s]) => (
          <div key={l} className="pf-kpi"><span>{l}</span><b style={{ fontSize: 15 }}>{v}</b><small>{s}</small></div>))}
      </div>
      {reportLinks(d.symbol).length > 0 && (
        <Card title="Reports and filings">
          <div className="pf-row" style={{ flexWrap: 'wrap', gap: 14 }}>
            {reportLinks(d.symbol).map(([name, url, what]) => (
              <div key={name} style={{ maxWidth: 230 }}>
                <a className="pf-btn sm" href={url} target="_blank" rel="noreferrer">{name} ↗</a>
                <div className="pf-note">{what}</div>
              </div>
            ))}
          </div>
          <p className="pf-note">These open other websites. Their content belongs to them and is not checked by this app.</p>
        </Card>
      )}
      <Fincrux key={d.symbol} symbol={d.symbol} />
      <nav className="pf-secnav">{SECTIONS.map((s, i) => <a key={s} href={`#${slug(s)}`}>{i + 1}. {s}</a>)}</nav>

      <Section n={1} title="Investment Snapshot">
        <div className="pf-grid2">
          <Card title="Key facts"><ul className="pf-ul">
            {[
              qm('revenue_growth')?.value != null && `Revenue growth (latest FY): ${pct(qm('revenue_growth')!.value, 1, true)}; 3-year CAGR ${pct(qm('revenue_cagr_3y')?.value, 1, true)}`,
              qm('operating_margin')?.value != null && `Operating margin ${pct(qm('operating_margin')!.value, 1)}; net margin ${pct(qm('net_margin')?.value, 1)}; FCF margin ${pct(qm('fcf_margin')?.value, 1)}`,
              qm('roic')?.value != null && `ROIC ${pct(qm('roic')!.value, 1)}; ROE ${pct(qm('roe')?.value, 1)}`,
              qm('net_debt_to_ebitda')?.value != null && `Net debt / EBITDA ${num(qm('net_debt_to_ebitda')!.value)}x`,
              d.valuation.pe_ttm_provider.value != null && `P/E (TTM) ${num(d.valuation.pe_ttm_provider.value)}x; EV/EBITDA ${num(d.valuation.ev_ebitda.value)}x`,
            ].filter(Boolean).map((t, i) => <li key={i}>{t as string}</li>)}</ul></Card>
          <Card title="How to read this page"><p style={{ margin: 0 }}>Every figure is tagged <Basis b="OBSERVED" /> (reported by a source), <Basis b="DERIVED" /> (calculated from reported data, formula shown) or <Basis b="UNAVAILABLE" /> (with the reason). Nothing is replaced with zero. This page gives no target price and no buy/sell rating.</p></Card>
        </div>
      </Section>

      <Section n={2} title="Business Overview">
        {d.business.overview ? <><p style={{ whiteSpace: 'pre-wrap' }}>{d.business.overview}</p>{d.business.filed ? <p className="pf-note">Source: company 10-K filed {fdate(d.business.filed)} — <a href={d.business.source ?? '#'} target="_blank" rel="noreferrer">SEC filing</a>. Excerpt of Item 1.</p> : <p className="pf-note">Source: <a href={d.business.source ?? '#'} target="_blank" rel="noreferrer">Yahoo Finance company profile</a>, not a company filing.</p>}</> : <div className="pf-gap"><b>Unavailable</b> — {d.business.reason}</div>}
      </Section>

      <Section n={3} title="Industry & Competition">
        <p>Sector: <b>{d.industry.sector ?? 'n/a'}</b> · Industry: <b>{d.industry.industry ?? 'n/a'}</b> · Peers: {d.industry.peers.join(', ') || 'none identified'}</p>
        <p className="pf-note">{d.industry.note}</p>
        {d.risks.filter((r) => r.category === 'Competitive').map((r, i) => <div key={i} className="pf-gap"><b>As stated by the company</b> — {r.risk}</div>)}
      </Section>

      <Section n={4} title="Financial Performance">
        <FinTable d={d} keys={['revenue', 'revenue_growth', 'gross_profit', 'gross_margin', 'operating_income', 'operating_margin', 'net_income', 'net_margin', 'eps']} />
        <div className="pf-grid2"><Card title="Revenue"><ColumnChart width={520} labels={labels} series={[{ name: 'Revenue', values: series(d, 'revenue') }]} format={(v) => money(v, ccy)} /></Card>
          <Card title="Revenue growth"><ColumnChart width={520} labels={labels} series={[{ name: 'Growth', values: series(d, 'revenue_growth') }]} format={(v) => pct(v, 0)} /></Card></div>
        <Card title="EPS (diluted)"><ColumnChart labels={labels} series={[{ name: 'EPS', values: series(d, 'eps') }]} format={(v) => v.toFixed(2)} height={170} /></Card>
      </Section>

      <Section n={5} title="Growth & Profitability">
        <Card title="Margins"><LineChart dates={periods} height={220} format={(v) => pct(v, 0)} series={['gross_margin', 'operating_margin', 'net_margin', 'fcf_margin'].map((k, i) => ({ name: k.replace('_', ' '), values: series(d, k), color: PALETTE[i] }))} /></Card>
        <div className="pf-scroll"><table className="pf-table pf-metrics"><thead><tr><th>Metric</th><th>Value</th><th>Basis</th><th>Formula / reason</th></tr></thead><tbody>
          <MetricRow label="ROE" m={q.roe} f={(v) => pct(v, 1)} /><MetricRow label="ROA" m={q.roa} f={(v) => pct(v, 1)} /><MetricRow label="ROIC" m={q.roic} f={(v) => pct(v, 1)} />
          <MetricRow label="Revenue growth (latest)" m={q.revenue_growth} f={(v) => pct(v, 1)} /><MetricRow label="Revenue CAGR 3Y" m={q.revenue_cagr_3y} f={(v) => pct(v, 1)} /><MetricRow label="Revenue CAGR 5Y" m={q.revenue_cagr_5y} f={(v) => pct(v, 1)} />
          <MetricRow label="EPS CAGR 3Y" m={q.eps_cagr_3y} f={(v) => pct(v, 1)} /><MetricRow label="Net income CAGR 3Y" m={q.net_income_cagr_3y} f={(v) => pct(v, 1)} />
          <MetricRow label="FCF conversion" m={q.fcf_conversion} f={(v) => v.toFixed(2)} /></tbody></table></div>
      </Section>

      <Section n={6} title="Cash Flow">
        <FinTable d={d} keys={['operating_cash_flow', 'capital_expenditures', 'free_cash_flow', 'fcf_margin']} />
        <Card title="Operating cash flow and free cash flow"><ColumnChart width={640} labels={labels} series={[{ name: 'Operating cash flow', values: series(d, 'operating_cash_flow') }, { name: 'Free cash flow', values: series(d, 'free_cash_flow') }]} format={(v) => money(v, ccy)} /></Card>
      </Section>

      <Section n={7} title="Balance Sheet & Capital Structure">
        <FinTable d={d} keys={['cash', 'debt', 'net_debt', 'total_assets', 'total_liabilities', 'equity']} />
        <Card title="Cash and debt"><ColumnChart width={640} labels={labels} series={[{ name: 'Cash', values: series(d, 'cash') }, { name: 'Debt', values: series(d, 'debt') }]} format={(v) => money(v, ccy)} /></Card>
        <div className="pf-scroll"><table className="pf-table pf-metrics"><thead><tr><th>Metric</th><th>Value</th><th>Basis</th><th>Formula / reason</th></tr></thead><tbody>
          <MetricRow label="Debt / equity" m={q.debt_to_equity} f={(v) => v.toFixed(2)} /><MetricRow label="Net debt / EBITDA" m={q.net_debt_to_ebitda} f={(v) => v.toFixed(2)} /><MetricRow label="Interest coverage" m={q.interest_coverage} f={(v) => `${v.toFixed(1)}x`} /><MetricRow label="Current ratio" m={q.current_ratio} f={(v) => v.toFixed(2)} /></tbody></table></div>
      </Section>

      <Section n={8} title="Valuation">
        <div className="pf-scroll"><table className="pf-table pf-metrics"><thead><tr><th>Multiple</th><th>Value</th><th>Basis</th><th>Definition / reason</th></tr></thead><tbody>
          <MetricRow label="P/E (annual EPS)" m={d.valuation.pe} f={(v) => `${v.toFixed(1)}x`} /><MetricRow label="P/E (TTM, provider)" m={d.valuation.pe_ttm_provider} f={(v) => `${v.toFixed(1)}x`} />
          <MetricRow label="Forward P/E (provider)" m={d.valuation.forward_pe_provider} f={(v) => `${v.toFixed(1)}x`} /><MetricRow label="P/B" m={d.valuation.pb} f={(v) => `${v.toFixed(1)}x`} />
          <MetricRow label="EV / Revenue" m={d.valuation.ev_revenue} f={(v) => `${v.toFixed(1)}x`} /><MetricRow label="EV / EBITDA" m={d.valuation.ev_ebitda} f={(v) => `${v.toFixed(1)}x`} /><MetricRow label="EV / FCF" m={d.valuation.ev_fcf} f={(v) => `${v.toFixed(1)}x`} />
          <MetricRow label="FCF yield" m={d.valuation.fcf_yield} f={(v) => pct(v, 1)} /><MetricRow label="PEG" m={d.valuation.peg} f={(v) => v.toFixed(2)} /></tbody></table></div>
        <p className="pf-note">{d.valuation.as_of_note} {d.valuation.no_target_price}</p>
        <div className="pf-grid2">{Object.entries(d.valuation.history).map(([k, item]) => (
          <Card key={k} title={`${item.label} — own history (provider annual series)`}>
            <ColumnChart width={520} labels={item.points.map((p) => p.period.slice(0, 4))} series={[{ name: item.label, values: item.points.map((p) => p.value) }]} format={(v) => v.toFixed(0)} height={150} />
            {item.context && item.current != null && <p className="pf-note">Current {item.current.toFixed(1)}x vs {item.context.n}-year range {item.context.min.toFixed(1)}–{item.context.max.toFixed(1)}x (median {item.context.median.toFixed(1)}x): {item.context.percentile >= 0.999 ? 'at the top of its range' : item.context.percentile <= 0.001 ? 'at the bottom of its range' : `above ${(item.context.percentile * 100).toFixed(0)}% of past readings`}.</p>}
          </Card>))}</div>
        {Object.keys(d.valuation.peer_statistics).length > 0 && <p className="pf-note">Peer medians — {Object.entries(d.valuation.peer_statistics).map(([k, s]) => `${s.label} ${/margin|roe|growth|yield/i.test(k) ? pct(s.median, 1) : s.median.toFixed(1)} (n=${s.n})`).join(' · ')}</p>}
      </Section>

      <Section n={9} title="Peer Comparison"><PeerTable d={d} /></Section>
      <Section n={10} title="Historical Price Performance"><PriceSection d={d} /></Section>

      <Section n={11} title="Risks">
        {d.risks.length === 0 ? <div className="pf-gap"><b>None derived</b> — no risks were identified from the available data.</div> : (
          <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Category</th><th>Risk</th><th>Evidence</th><th>Potential transmission</th><th>Source</th></tr></thead>
            <tbody>{d.risks.map((r, i) => <tr key={i}><td><span className="pf-tag">{r.category}</span></td><td style={{ whiteSpace: 'normal', textAlign: 'left', minWidth: 220 }}>{r.risk}</td><td style={{ whiteSpace: 'normal', textAlign: 'left', minWidth: 220 }} className="pf-dim">{r.evidence}</td>
              <td style={{ whiteSpace: 'normal', textAlign: 'left', minWidth: 200 }} className="pf-dim">{r.transmission}</td><td style={{ whiteSpace: 'normal', textAlign: 'left' }}><Basis b={r.kind} /><div className="pf-dim" style={{ fontSize: 11 }}>{r.source.startsWith('http') ? <a href={r.source} target="_blank" rel="noreferrer">SEC 10-K</a> : r.source}</div></td></tr>)}</tbody></table></div>
        )}
        <p className="pf-note">Filing-stated risks are the company’s own headings, verbatim. Financial risks are rule-based on thresholds visible in their evidence. Transmission mechanisms are qualitative.</p>
      </Section>

      <Section n={12} title="Catalysts">
        <div className="pf-grid3">
          {([['Near term', d.catalysts.near_term], ['Medium term', d.catalysts.medium_term]] as const).map(([t, items]) => (
            <Card key={t} title={t}>{items.length ? items.map((c, i) => <div key={i} style={{ marginBottom: 8 }}><b>{c.title}</b><div className="pf-dim" style={{ fontSize: 12 }}>{c.evidence}</div><Basis b={c.basis} /> <span className="pf-dim" style={{ fontSize: 11 }}>{c.source}</span></div>) : <div className="pf-dim">Nothing identified from the available data.</div>}</Card>))}
          <Card title="Long term"><div className="pf-dim">{d.catalysts.long_term_note}</div></Card>
        </div>
        <p className="pf-note">{d.catalysts.disclaimer}</p>
      </Section>

      <Section n={13} title="News & Recent Developments">
        {d.news.items.length === 0 ? <div className="pf-gap"><b>Unavailable</b> — no recent articles were returned.{d.news.errors.map((e) => ` ${e.reason}.`).join('')}</div> : d.news.items.map((n, i) => (
          <div key={i} className="pf-news-item pf-news"><span className={`pf-tag ${n.sentiment}`}>{n.sentiment}</span> <a href={n.url} target="_blank" rel="noreferrer">{n.headline}</a><div className="pf-dim">{n.source} · {fdate(n.published_at)}</div></div>))}
        <p className="pf-note">Sentiment is the tone of the headline only; it is not a forecast of the share price. See “What changed?” in section 16.</p>
      </Section>

      <Section n={14} title="Earnings & Events">
        {d.earnings.next && <p>Next release: <b>{fdate(d.earnings.next.date)}</b>{d.earnings.next.hour ? ` (${d.earnings.next.hour === 'amc' ? 'after market' : d.earnings.next.hour === 'bmo' ? 'before market' : d.earnings.next.hour})` : ''} · consensus EPS {d.earnings.next.epsEstimate == null ? 'n/a' : Number(d.earnings.next.epsEstimate).toFixed(2)}{d.earnings.next.revenueEstimate ? ` · revenue ${money(d.earnings.next.revenueEstimate, ccy)}` : ''}</p>}
        {!d.earnings.available ? <div className="pf-gap"><b>Unavailable</b> — {d.earnings.reason}</div> : (
          <>
            <div className="pf-kpis"><div className="pf-kpi"><span>Announcements studied</span><b>{d.earnings.distribution.n}</b></div><div className="pf-kpi"><span>Median reaction</span><b>{pct(d.earnings.distribution.median, 1, true)}</b></div>
              <div className="pf-kpi"><span>Interquartile</span><b style={{ fontSize: 15 }}>{pct(d.earnings.distribution.p25, 1, true)} to {pct(d.earnings.distribution.p75, 1, true)}</b></div><div className="pf-kpi"><span>Positive share</span><b>{pct(d.earnings.distribution.positive_share, 0)}</b></div></div>
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Announced</th><th>Timing</th><th>Share reaction</th><th>vs market</th><th>EPS surprise</th></tr></thead>
              <tbody>{d.earnings.events.map((e) => <tr key={e.announced}><td>{fdate(e.announced)}</td><td>{e.timing.replace('_', ' ')}</td><td className={tone(e.reaction)}>{pct(e.reaction, 1, true)}</td><td className={tone(e.market_adjusted ?? null)}>{pct(e.market_adjusted, 1, true)}</td><td>{e.eps_surprise_pct == null ? 'n/a' : `${(Math.abs(e.eps_surprise_pct) < 0.05 ? 0 : e.eps_surprise_pct).toFixed(1)}%`}</td></tr>)}</tbody></table></div>
            <p className="pf-note">{/\.(NS|BO)$/i.test(d.symbol) ? 'Dates come from the Yahoo Finance earnings calendar; the time of day is not reported, so each reaction covers two sessions.' : 'Dates are SEC 8-K Item 2.02 filings; reactions are measured on observed prices from the first tradable session.'} {d.earnings.conditioning.reason}</p>
          </>
        )}
      </Section>

      <Section n={15} title="Bull / Base / Bear Scenarios">
        {!d.scenarios.available ? <div className="pf-gap"><b>Unavailable</b> — {d.scenarios.reason}</div> : (
          <>
            <div className="pf-banner" style={{ borderColor: 'var(--pf-line)', background: 'var(--pf-panel)', color: 'var(--pf-dim)' }}><b>{d.scenarios.label}.</b> {d.scenarios.method}</div>
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Scenario</th><th>Revenue growth</th><th>Operating margin</th><th>FCF margin</th>{d.scenarios.scenarios!.base.years.map((y) => <th key={y.year}>Revenue {y.year}</th>)}<th>Operating income {d.scenarios.scenarios!.base.years.slice(-1)[0].year}</th></tr></thead>
              <tbody>{(['bear', 'base', 'bull'] as const).map((k) => { const s = d.scenarios.scenarios![k]; return <tr key={k}><td style={{ textTransform: 'capitalize' }}><b>{k}</b></td><td>{pct(s.assumptions.revenue_growth, 1)}</td><td>{pct(s.assumptions.operating_margin, 1)}</td><td>{pct(s.assumptions.fcf_margin, 1)}</td>{s.years.map((y) => <td key={y.year}>{money(y.revenue, ccy)}</td>)}<td>{money(s.years.slice(-1)[0].operating_income, ccy)}</td></tr> })}</tbody></table></div>
          </>
        )}
      </Section>

      <Section n={16} title="AI Equity Research"><AiResearch symbol={d.symbol} /><DocumentAnalysis symbol={d.symbol} company={h.company} /></Section>

      <Section n={17} title="Sources & Data Gaps">
        <div className="pf-grid2">
          <Card title="Sources"><table className="pf-table"><tbody>{d.sources.map((s, i) => <tr key={i}><td style={{ textAlign: 'left', whiteSpace: 'normal' }}><b>{s.name}</b><div className="pf-dim" style={{ fontSize: 12 }}>{s.used_for}{s.reference ? ` · ${s.reference}` : ''}{s.url ? ' · ' : ''}{s.url && <a href={s.url} target="_blank" rel="noreferrer">link</a>}</div></td></tr>)}</tbody></table></Card>
          <Card title="Data gaps">{d.data_gaps.length ? d.data_gaps.map((g, i) => <div key={i} className="pf-gap">{g}</div>) : <div className="pf-dim">No gaps recorded.</div>}</Card>
        </div>
        <p className="pf-note">{d.disclosure} Generated {fdate(d.generated_at)} · report version {d.version}.</p>
      </Section>
    </div>
  )
}
