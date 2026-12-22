import { Verdict } from './Verdict'
import { MonthBars } from './MonthBars'
import { ImpactTab } from './ImpactTab'
import { WhatIf } from './WhatIf'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { deletePortfolio, duplicatePortfolio, getAnalysis, rebalancePortfolio, errorMessage, type Analysis, type Metric } from '../lib/api/portfolio'
import { HBars, Heatmap, LineChart } from './charts'
import { ChatTab, HealthTab, NewsTab, ScenariosTab } from './DetailTabs'
import { DailyTab } from './DailyTab'
import { HighLow } from './HighLow'
import { fdate, money, num, pct, PALETTE, tone } from './format'
import { Card, ErrorBox, Gaps, Kpi, Loading, MockTag, useAsync } from './ui'

const TABS = ['Simulator', 'Metrics', 'Scenarios', 'Daily', 'Health', 'News', 'Impact', 'AI Chat'] as const
type Tab = (typeof TABS)[number]
/** Plain-language tab names; the keys above stay as the ?tab= link values. */
const TAB_TEXT: Record<Tab, [string, string]> = {
  Simulator: ['Performance', 'How the value of this portfolio changed over time.'],
  Metrics: ['Numbers', 'Returns and risk figures in detail.'],
  Scenarios: ['What-if ranges', 'A range of possible outcomes, estimated from past data. Not a forecast.'],
  Daily: ['Daily analysis', 'Compare each stock with its industry, and see why it had big days.'],
  Health: ['Health check', 'Scores showing where this portfolio is strong or weak.'],
  News: ['News', 'Recent headlines about your stocks.'],
  Impact: ['News impact', 'Type or paste a piece of news and see what it could do to your stocks.'],
  'AI Chat': ['Ask AI', 'Ask questions about this portfolio in your own words.'],
}
const RANGES = ['Since inception', '1M', '3M', '6M', '1Y', '3Y', '5Y', 'MAX'] as const
const RANGE_DAYS: Record<string, number> = { '1M': 31, '3M': 92, '6M': 183, '1Y': 366, '3Y': 1096, '5Y': 1827 }

function Simulator({ a }: { a: Analysis }) {
  const [range, setRange] = useState<string>('Since inception')
  const [basis, setBasis] = useState<'total' | 'price'>('price')
  // What to line up against the index: 'total' is the whole portfolio, anything else is a company symbol.
  const [picked, setPicked] = useState<string[]>(['total'])
  const [combine, setCombine] = useState(false)
  const ccy = a.portfolio.base_currency
  const s = a.series!
  const bench = a.metrics.benchmark
  const view = useMemo(() => {
    let from = 0
    if (RANGE_DAYS[range]) {
      const cutoff = new Date(s.dates[s.dates.length - 1]).getTime() - RANGE_DAYS[range] * 86400000
      from = Math.max(0, s.dates.findIndex((d) => new Date(d).getTime() >= cutoff))
    }
    const cut = <T,>(v: T[]) => v.slice(from)
    return {
      dates: cut(s.dates), total: cut(s.portfolio), price: cut(s.price_basis), benchmark: s.benchmark ? cut(s.benchmark) : null,
      holdings: Object.fromEntries(Object.entries(s.holdings).map(([k, v]) => [k, cut(v)])),
    }
  }, [range, s])
  const chg = (v: number[] | null) => (v && v.length > 1 ? v[v.length - 1] / v[0] - 1 : null)
  const shown = basis === 'total' ? view.total : view.price
  const benchName = bench.price_label ?? `${bench.label} Price Return`
  const totalName = `${a.portfolio.name} — ${basis === 'total' ? 'Total Return (incl. dividends)' : 'Price Return'}`
  const symbols = Object.keys(view.holdings)
  const money_mode = picked.length === 1 && picked[0] === 'total'
  // Companies have different sizes, so they are compared as % change from the start of the range.
  const rebase = (v: number[]) => { const first = v.find((x) => x > 0); return v.map((x) => (first && x > 0 ? x / first - 1 : NaN)) }
  const series = money_mode
    ? [{ name: totalName, values: shown, color: PALETTE[0] }, ...(view.benchmark ? [{ name: benchName, values: view.benchmark, color: PALETTE[1] }] : [])]
    : [
        ...(picked.includes('total') ? [{ name: totalName, values: rebase(shown), color: PALETTE[0] }] : []),
        ...symbols.flatMap((k, i) => (picked.includes(k) ? [{ name: k, values: rebase(view.holdings[k]), color: PALETTE[(i + 2) % PALETTE.length] }] : [])),
        ...(view.benchmark ? [{ name: benchName, values: rebase(view.benchmark), color: PALETTE[1] }] : []),
      ]
  // Two or more companies can also be added together and shown as one line.
  const chosen = symbols.filter((k) => picked.includes(k))
  if (combine && chosen.length > 1) {
    const sum = view.dates.map((_, i) => (chosen.every((k) => view.holdings[k][i] > 0) ? chosen.reduce((t, k) => t + view.holdings[k][i], 0) : NaN))
    const names = chosen.map((k) => k.replace(/\.(NS|BO)$/, '')).join(' + ')
    for (let i = series.length - 1; i >= 0; i--) if (chosen.includes(series[i].name)) series.splice(i, 1)
    series.unshift({ name: `${names} combined`, values: rebase(sum), color: PALETTE[2] })
  }
  const toggle = (k: string) => setPicked((old) => { const next = old.includes(k) ? old.filter((x) => x !== k) : [...old, k]; return next.length ? next : ['total'] })
  const sm = a.summary
  return (
    <>
      <Card title="Portfolio value vs benchmark">
        <div className="pf-row" style={{ justifyContent: 'space-between' }}>
          <div className="pf-range">{RANGES.map((r) => <button key={r} className={`pf-btn sm ${range === r || (r === 'MAX' && range === 'Since inception') ? 'on' : ''}`} onClick={() => setRange(r === 'MAX' ? 'Since inception' : r)}>{r}</button>)}</div>
          <div className="pf-range">
            <button className={`pf-btn sm ${basis === 'price' ? 'on' : ''}`} onClick={() => setBasis('price')}>Price return</button>
            <button className={`pf-btn sm ${basis === 'total' ? 'on' : ''}`} onClick={() => setBasis('total')}>Total return</button>
          </div>
        </div>
        <div className="pf-range" role="group" aria-label={`Compare with ${benchName}`}>
          <span className="pf-dim">Compare with {bench.label}:</span>
          {[['total', 'Total portfolio'], ...symbols.map((k) => [k, k.replace(/\.(NS|BO)$/, '')])].map(([k, text]) => (
            <button key={k} className={`pf-btn sm ${picked.includes(k) ? 'on' : ''}`} aria-pressed={picked.includes(k)} onClick={() => toggle(k)}>{text}</button>
          ))}
          {chosen.length > 1 && (
            <label className="pf-combine"><input type="checkbox" checked={combine} onChange={(e) => setCombine(e.target.checked)} /> Add selected companies together</label>
          )}
        </div>
        <LineChart dates={view.dates} series={series} format={(v) => (money_mode ? money(v, ccy) : pct(v, 0, true))} baseline={money_mode ? sm.invested : 0} area={money_mode} />
        {!money_mode && <div className="pf-note">Lines show % change from the start of the range. Company lines include dividends; the index does not.</div>}
        <div className="pf-note">
          Selected range — portfolio price return <b className={tone(chg(view.price))}>{pct(chg(view.price), 1, true)}</b>
          {basis === 'total' && <> · total return <b className={tone(chg(view.total))}>{pct(chg(view.total), 1, true)}</b></>}
          {view.benchmark && <> · {bench.price_label} <b className={tone(chg(view.benchmark))}>{pct(chg(view.benchmark), 1, true)}</b></>}.
          {' '}{basis === 'total' && view.benchmark ? 'The benchmark excludes dividends, so it is like-for-like only against Price return. ' : ''}
          {money_mode ? 'Dashed line = invested capital.' : 'Dashed line = no change.'} Resolution: {s.resolution}.
        </div>
      </Card>
      <div className="pf-kpis pf-onerow">
        <Kpi label="Initial value" value={money(sm.invested, ccy)} sub={`on ${fdate(a.execution_start)}`} />
        <Kpi label="Current value" value={money(sm.current_value, ccy)} sub={`as of ${fdate(a.as_of)}`} />
        <Kpi label="Absolute gain" value={money(sm.absolute_gain, ccy)} tone={tone(sm.absolute_gain)} />
        <Kpi label="Price return" value={pct(sm.price_only_return, 1, true)} tone={tone(sm.price_only_return)} sub="excludes dividends" />
        <Kpi label="Total return" value={pct(sm.total_return.value, 1, true)} tone={tone(sm.total_return.value)} sub="includes dividends" />
        <Kpi label="CAGR" value={sm.annualized_return.value === null ? 'n/a' : pct(sm.annualized_return.value, 1, true)} sub={sm.annualized_return.reason ?? `${sm.days_held} days, total-return basis`} />
        {bench.available && <Kpi label={`vs ${bench.price_label}`} value={pct(bench.excess_price_return, 1, true)} tone={tone(bench.excess_price_return)} sub={`price return ${pct(bench.portfolio_price_return, 1, true)} vs ${pct(bench.total_return, 1, true)}`} />}
      </div>
      <HighLow dates={view.dates} total={shown} basis={basis} holdings={view.holdings} ccy={ccy} range={range} daily={/daily/i.test(s.resolution)} />
      <Card title="Holdings — per-security reconstruction">
        <div className="pf-scroll">
          <table className="pf-table">
            <thead><tr><th>Holding</th><th>Executed</th><th>Initial</th><th>Price paid</th><th>Shares</th><th>Price now</th><th>Value now</th><th>Total return</th><th>Contribution</th><th>Weight</th><th>Splits</th><th>Dividends</th></tr></thead>
            <tbody>
              {a.holdings.map((h) => (
                <tr key={h.symbol}>
                  <td><b>{h.symbol}</b> <span className="pf-dim">{h.sector ?? ''}</span>{h.stale && <span className="pf-tag"> STALE</span>}</td>
                  <td>{fdate(h.execution_date)}</td><td>{money(h.initial_amount, ccy)}</td>
                  <td>{num(h.purchase_price_as_traded)} <span className="pf-dim">{h.currency}</span></td>
                  <td>{num(h.shares_as_traded, 2)}{h.shares_split_adjusted !== h.shares_as_traded && <span className="pf-dim"> ({num(h.shares_split_adjusted, 2)} split-adj.)</span>}</td>
                  <td>{num(h.current_price)}</td><td>{money(h.current_value, ccy)}</td>
                  <td className={tone(h.return_pct)}>{pct(h.return_pct, 1, true)}</td><td className={tone(h.contribution_pct)}>{pct(h.contribution_pct, 1, true)}</td>
                  <td>{pct(h.weight_current, 1)}</td><td>{h.splits_since.length ? h.splits_since.map((x) => `${fdate(x.date)}: ${x.ratio}:1`).join(', ') : '—'}</td>
                  <td>{h.dividends_since_total_local ? money(h.dividends_since_total_local, h.currency) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="pf-note">Shares come from the allocation at the first available trading price on or after the start date. Prices are split-adjusted; the total-return series reinvests dividends. Contribution = holding gain ÷ total invested capital.</div>
      </Card>
    </>
  )
}

interface Row { name: string; metric: Metric; fmt: (v: number) => string; what: string; hint?: string | null }

function Metrics({ a }: { a: Analysis }) {
  const r = a.metrics.risk
  const c = a.construction
  const rows: Row[] = [
    { name: 'CAGR', metric: a.summary.annualized_return, fmt: (v) => pct(v, 1, true), what: 'Annualized growth rate between the start and as-of date (total-return basis, calendar days). Not computed for periods under 30 days.' },
    { name: 'Volatility', metric: r.volatility, fmt: (v) => pct(v), what: 'Annualized standard deviation of daily returns (× √252). Higher means larger swings in value.' },
    { name: 'Beta', metric: r.beta, fmt: (v) => num(v), what: `Sensitivity of daily returns to the ${a.metrics.benchmark.label}; 1.0 moves with it. Needs at least 60 overlapping days.` },
    { name: 'Sharpe ratio', metric: r.sharpe, fmt: (v) => num(v), what: 'Excess return per unit of total volatility, using the assumed risk-free rate.', hint: r.sharpe.note },
    { name: 'Sortino ratio', metric: r.sortino, fmt: (v) => num(v), what: 'Like Sharpe, but only downside volatility counts as risk.' },
    { name: 'Maximum drawdown', metric: r.max_drawdown, fmt: (v) => pct(v), what: 'Largest peak-to-trough fall over the whole period, with dividends included. The Performance tab shows a price-only figure until you pick Total return.', hint: r.max_drawdown.peak_date ? `${fdate(r.max_drawdown.peak_date)} → ${fdate(r.max_drawdown.trough_date)}${r.max_drawdown.recovery_date ? `, recovered ${fdate(r.max_drawdown.recovery_date)}` : ', not yet recovered'}` : null },
    { name: 'Downside deviation', metric: r.downside_deviation, fmt: (v) => pct(v), what: 'Annualized volatility of returns below the risk-free rate; ignores upside moves.' },
    { name: 'Average correlation', metric: c.average_correlation, fmt: (v) => num(v), what: 'Mean pairwise correlation of holding returns. Lower values mean holdings diversify each other.' },
    { name: 'VaR 95% (1-day)', metric: r.var.var_pct, fmt: (v) => pct(v, 2), what: 'Historical-simulation loss threshold: on 95% of days the loss was smaller.', hint: r.var.var_amount.value ? `≈ ${money(r.var.var_amount.value, a.portfolio.base_currency)} on today’s value` : null },
    { name: 'CVaR 95%', metric: r.var.cvar_pct, fmt: (v) => pct(v, 2), what: 'Average loss on the worst 5% of days (expected shortfall).' },
    { name: 'Effective holdings', metric: c.concentration.effective_holdings, fmt: (v) => num(v, 1), what: '1 ÷ HHI: the number of equal-weight holdings that would be as concentrated as this portfolio.', hint: `top: ${c.concentration.top_holding ?? '—'} ${pct(c.concentration.top_holding_pct.value, 0)}` },
  ]
  const bench = a.metrics.benchmark
  return (
    <>
      <Card title="Risk & return metrics">
        <div className="pf-scroll">
          <table className="pf-table pf-metrics">
            <thead><tr><th>Metric</th><th>Value</th><th>Verdict</th><th>What it measures</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.name}>
                  <td>{m.name}</td>
                  <td className={m.metric.value === null ? 'pf-dim' : ''}>{m.metric.value === null ? 'Unavailable' : m.fmt(m.metric.value)}</td>
                  <td><Verdict name={m.name} value={m.metric.value} shown={m.metric.value === null ? '' : m.fmt(m.metric.value)} /></td>
                  <td>{m.what}{m.metric.value === null && m.metric.reason && <div className="pf-gap" style={{ marginTop: 4 }}><b>Data gap</b> — {m.metric.reason}</div>}{m.metric.value !== null && m.hint && <div>{m.hint}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="pf-grid2" style={{ marginTop: 14 }}>
        <Card title={`Benchmark-relative — ${bench.price_label ?? bench.label}`}>
          {bench.available ? (
            <table className="pf-table"><tbody>
              <tr><td>Portfolio price return</td><td>{pct(bench.portfolio_price_return, 1, true)}</td></tr>
              <tr><td>{bench.price_label}</td><td>{pct(bench.total_return, 1, true)}</td></tr>
              <tr><td>Excess (like-for-like, price)</td><td className={tone(bench.excess_price_return)}>{pct(bench.excess_price_return, 1, true)}</td></tr>
              <tr><td>Portfolio total return (incl. dividends)</td><td>{pct(a.summary.total_return.value, 1, true)}</td></tr>
              <tr><td>Alpha (annual, Jensen)</td><td>{r.alpha_annual.value === null ? r.alpha_annual.reason : pct(r.alpha_annual.value)}</td></tr>
              <tr><td>Tracking error</td><td>{bench.tracking_error?.value == null ? '—' : pct(bench.tracking_error.value)}</td></tr>
            </tbody></table>
          ) : <div className="pf-gap"><b>Benchmark unavailable</b> — {bench.reason}</div>}
          <p className="pf-note">{bench.currency_note} The benchmark is a price index, so it is compared with the portfolio’s price return; the total return (with dividends) is shown for reference, not as a like-for-like comparison.</p>
        </Card>
        <Card title="Monthly returns (last 12)"><MonthBars rows={a.metrics.returns.monthly.slice(-12)} /></Card>
        <Card title="Sector exposure"><HBars rows={c.sector_exposure.map((x) => ({ name: x.name, value: x.weight }))} format={(v) => pct(v, 0)} /></Card>
        <Card title="Geographic & currency exposure">
          <HBars rows={c.geographic_exposure.map((x) => ({ name: x.name, value: x.weight }))} format={(v) => pct(v, 0)} />
          <div style={{ height: 10 }} />
          <HBars rows={c.currency_exposure.map((x) => ({ name: x.name, value: x.weight }))} format={(v) => pct(v, 0)} />
        </Card>
        <Card title="Drawdown (includes dividends)">
          {a.series && <LineChart dates={a.series.dates} series={[{ name: 'Drawdown', values: a.series.drawdown, color: '#d13b5a' }]} format={(v) => pct(v, 0)} height={200} area />}
          {a.drawdown_episodes.map((e, i) => <div key={i} className="pf-note">{pct(e.depth)} — peak {fdate(e.peak_date)}, trough {fdate(e.trough_date)}, {e.recovery_date ? `recovered ${fdate(e.recovery_date)}` : 'not yet recovered'}</div>)}
        </Card>
        <Card title="Holding correlation">
          {c.correlation ? <Heatmap names={c.correlation.symbols} matrix={c.correlation.matrix} /> : <div className="pf-gap"><b>Unavailable</b> — {c.average_correlation.reason}</div>}
        </Card>
      </div>
      <Advanced a={a} />
      <Gaps gaps={a.data_gaps} />
      <Card title="Methodology">{a.methodology.map((m, i) => <div key={i} className="pf-note">• {m}</div>)}</Card>
    </>
  )
}

function Advanced({ a }: { a: Analysis }) {
  const adv = a.advanced
  if (!adv) return null
  const rc = adv.risk_contribution
  const sy = adv.systematic_vs_idiosyncratic
  const ac = adv.active
  return (
    <Card title="Institutional risk analytics (CFA-style)">
      <div className="pf-grid2 pf-wide">
        <div>
          <div className="pf-sent-label">Risk contribution (current weights)</div>
          {rc.available && rc.holdings ? (
            <>
              <table className="pf-table"><thead><tr><th>Holding</th><th>Weight</th><th>Standalone vol</th><th>Marginal contrib.</th><th>Share of risk</th></tr></thead>
                <tbody>{rc.holdings.map((h) => <tr key={h.symbol}><td>{h.symbol}</td><td>{pct(h.weight, 0)}</td><td>{pct(h.standalone_volatility, 1)}</td><td>{num(h.marginal_contribution, 3)}</td><td><b>{pct(h.pct_of_risk, 0)}</b></td></tr>)}</tbody></table>
              <p className="pf-note">Portfolio volatility {pct(rc.portfolio_volatility, 1)} · diversification ratio {num(rc.diversification_ratio)}. {rc.note}</p>
            </>
          ) : <div className="pf-gap"><b>Unavailable</b> — {rc.reason}</div>}
        </div>
        <div>
          <div className="pf-sent-label">Systematic vs idiosyncratic risk</div>
          {sy.available ? (
            <table className="pf-table"><tbody>
              <tr><td>Beta to {a.metrics.benchmark.label}</td><td>{num(sy.beta)}</td></tr>
              <tr><td>Systematic share of variance (R²)</td><td>{pct(sy.systematic_share, 0)}</td></tr>
              <tr><td>Idiosyncratic share</td><td>{pct(sy.idiosyncratic_share, 0)}</td></tr>
              <tr><td>Systematic / idiosyncratic volatility</td><td>{pct(sy.systematic_volatility, 1)} / {pct(sy.idiosyncratic_volatility, 1)}</td></tr>
            </tbody></table>
          ) : <div className="pf-gap"><b>Unavailable</b> — {sy.reason}</div>}
          <div className="pf-sent-label" style={{ marginTop: 12 }}>Active management (price basis vs benchmark)</div>
          {ac.available ? (
            <table className="pf-table"><tbody>
              <tr><td>Active return (annualized)</td><td className={tone(ac.active_return_annual)}>{pct(ac.active_return_annual, 1, true)}</td></tr>
              <tr><td>Tracking error</td><td>{pct(ac.tracking_error, 1)}</td></tr>
              <tr><td>Information ratio</td><td>{ac.information_ratio === null || ac.information_ratio === undefined ? '—' : num(ac.information_ratio)}</td></tr>
            </tbody></table>
          ) : <div className="pf-gap"><b>Unavailable</b> — {ac.reason}</div>}
        </div>
      </div>
    </Card>
  )
}

export function PortfolioDetailPage() {
  const { id } = useParams()
  const pid = Number(id)
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const requested = (params.get('tab') ?? '').toLowerCase()
  const [tab, setTab] = useState<Tab>(() => TABS.find((x) => x.toLowerCase() === requested) ?? 'Simulator')
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const analysis = useAsync(() => getAnalysis(pid), [pid])

  if (analysis.loading) return <Loading what="Computing portfolio analytics from historical prices" />
  if (analysis.error || !analysis.data) return <ErrorBox message={analysis.error ?? 'Unavailable'} retry={analysis.reload} />
  const a = analysis.data
  const t = a.tracking
  const ccy = a.portfolio.base_currency
  const mock = a.portfolio.mode === 'mock'

  const doRebalance = async () => {
    const date = window.prompt('Rebalance to equal weights on which date? (YYYY-MM-DD, empty = today)', '')
    if (date === null) return
    setBusy('rebalance')
    try { await rebalancePortfolio(pid, { mode: 'equal', date: date || undefined }); setMsg('Rebalanced to equal weights.'); analysis.reload() } catch (e) { setMsg(errorMessage(e)) } finally { setBusy(null) }
  }
  const doDuplicate = async () => { const c = await duplicatePortfolio(pid); navigate(`/portfolio/${c.id}`) }
  const doDelete = async () => { if (window.confirm(`Delete "${a.portfolio.name}"? This cannot be undone.`)) { await deletePortfolio(pid); navigate('/portfolio/list') } }

  const simulation = (
    <>
      {tab === 'Simulator' && (a.series ? <Simulator a={a} /> : <div className="pf-empty">No series available.</div>)}
      {tab === 'Metrics' && <Metrics a={a} />}
      {tab === 'Scenarios' && <><WhatIf a={a} /><ScenariosTab id={pid} ccy={ccy} /></>}
      {tab === 'Health' && <HealthTab a={a} />}
    </>
  )
  const isSimTab = tab === 'Simulator' || tab === 'Metrics' || tab === 'Scenarios' || tab === 'Health'

  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
        <div><h1 className="pf-h1">{a.portfolio.name} <MockTag mode={a.portfolio.mode} /></h1>
          <p className="pf-sub" style={{ margin: 0 }}>{a.holdings.map((h) => h.symbol).join(' · ')} · {ccy} · benchmark {a.metrics.benchmark.label}</p></div>
        <div className="pf-row">
          <Link to={`/portfolio/${pid}/edit`} className="pf-btn">Edit</Link>
          <button className="pf-btn" disabled={busy !== null} onClick={doRebalance}>Rebalance</button>
          <button className="pf-btn" onClick={doDuplicate}>Duplicate</button>
          <Link to={`/portfolio/compare?ids=${pid}`} className="pf-btn">Compare</Link>
          <button className="pf-btn danger" onClick={doDelete}>Delete</button>
        </div>
      </div>
      <div className="pf-datestrip">
        <div><span>Portfolio created</span><b>{fdate(t.created_at)}</b><small>{t.days_since_creation === 0 ? 'today' : `${t.days_since_creation} days ago`}</small></div>
        <div><span>Historical simulation start</span><b>{fdate(a.execution_start)}</b><small>{a.portfolio.start_date !== a.execution_start ? `requested ${fdate(a.portfolio.start_date)}; first trading day used` : 'reconstructed from actual prices'}</small></div>
      </div>
      {msg && <div className="pf-banner">{msg}</div>}
      {mock && (
        <div className="pf-zone live">
          <div className="pf-zone-head"><b>MOCK PORTFOLIO · Live mock tracking</b><span>Hypothetical — no real money. Measures change since the portfolio was created on {fdate(t.created_at)}, not the historical simulation.</span></div>
          <div className="pf-zone-body">
            <div className="pf-kpis">
              <Kpi label="Value now" value={money(t.current_value, ccy)} sub="on current prices" />
              <Kpi label="Change since creation" value={money(t.change_since_creation, ccy)} tone={tone(t.change_since_creation)} sub={`${pct(t.change_since_creation_pct, 1, true)} vs value on ${fdate(a.execution_start)}`} />
              <Kpi label="Daily change" value={t.daily_change ? pct(t.daily_change.pct, 2, true) : 'n/a'} tone={tone(t.daily_change?.pct)} sub={t.daily_change ? `${money(t.daily_change.amount, ccy)} on ${fdate(a.as_of)}` : 'no prior close'} />
              <Kpi label="Since your last visit" value={t.since_last_visit ? pct(t.since_last_visit.change_pct, 2, true) : 'first visit'} tone={tone(t.since_last_visit?.change)} sub={t.since_last_visit ? `since ${fdate(t.since_last_visit.previous_viewed_at)}` : 'recorded from now on'} />
            </div>
          </div>
        </div>
      )}
      {a.warnings.length > 0 && a.warnings.map((w, i) => <div key={i} className="pf-banner">{typeof w === 'string' ? w : (w as { message?: string }).message}</div>)}
      <div className="pf-tabs">{TABS.map((x) => <button key={x} className={`${tab === x ? 'on' : ''}`} onClick={() => setTab(x)}>{TAB_TEXT[x][0]}</button>)}</div>
      <p className="pf-sub">{TAB_TEXT[tab][1]}</p>
      {isSimTab ? (
        <div className="pf-zone sim">
          <div className="pf-zone-head"><b>Historical simulation</b><span>If this portfolio had been created on {fdate(a.execution_start)} · {fdate(a.execution_start)} → {fdate(a.as_of)} · {a.summary.days_held.toLocaleString()} days</span></div>
          <div className="pf-zone-body">{simulation}</div>
        </div>
      ) : (
        <>
          {tab === 'Daily' && <DailyTab id={pid} />}
          {tab === 'News' && <NewsTab id={pid} />}
          {tab === 'Impact' && <ImpactTab id={pid} symbols={a.holdings.map((h) => h.symbol)} />}
          {tab === 'AI Chat' && <ChatTab id={pid} />}
        </>
      )}
    </>
  )
}
