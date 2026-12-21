import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage } from '../lib/api/portfolio'
import { compareRuns, createStrategy, getFactors, listStrategies, parseStrategy, type Compare, type Factors, type Parsed, type Rule, type Spec } from '../lib/api/portfolioAlgo'
import { ColumnChart, LineChart } from './charts'
import { num, pct, PALETTE } from './format'
import { Card, ErrorBox, Loading, useAsync } from './ui'
import { ValidationBadge } from './AlgoLearn'

export const BLANK: Spec = {
  name: '', thesis: '', universe: { kind: 'custom', symbols: [] }, filters: [], filter_logic: 'AND', rank: { factor: 'momentum', params: { window: 126 }, direction: 'desc' }, top_n: 10,
  weighting: 'equal', rebalance: 'monthly', costs: { commission_bps: 5, spread_bps: 5, slippage_bps: 5, exchange_fee_bps: 0, tax_bps: 0 }, benchmark: '^GSPC', parameters: {}, param_grid: {},
}
const BENCH = [['^GSPC', 'S&P 500'], ['^IXIC', 'NASDAQ Composite'], ['^NSEI', 'NIFTY 50'], ['', 'None']]

export function AlgoHome() {
  const list = useAsync(listStrategies, [])
  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <div><h1 className="pf-h1">Algorithm Lab</h1>
          <p className="pf-sub">Learn a classic rule, test it on past prices, and see what it would have done to your own portfolio. Paper trading uses virtual money only.</p></div>
        <div className="pf-row"><Link className="pf-btn primary" to="/portfolio/algo/library">Strategy library — learn &amp; try</Link><Link className="pf-btn" to="/portfolio/algo/compare">Compare strategies</Link><Link className="pf-btn" to="/portfolio/algo/new">+ New strategy</Link></div>
      </div>
      {list.loading ? <Loading what="Loading strategies" /> : list.error ? <ErrorBox message={list.error} retry={list.reload} /> : list.data!.strategies.length === 0 ? (
        <div className="pf-empty">No strategies yet. <Link to="/portfolio/algo/library" style={{ color: 'var(--pf-accent)' }}>Start from the strategy library</Link>, or <Link to="/portfolio/algo/new" style={{ color: 'var(--pf-accent)' }}>Describe one in words or build rules visually.</Link></div>
      ) : (
        <Card title="My strategies"><div className="pf-scroll"><table className="pf-table">
          <thead><tr><th>Strategy</th><th>Universe</th><th>Rebalance</th><th>Version</th><th>Status</th><th>Backtest return</th><th>CAGR</th><th>Sharpe</th><th>Max DD</th></tr></thead>
          <tbody>{list.data!.strategies.map((s) => (
            <tr key={s.id}><td><Link to={`/portfolio/algo/${s.id}`}><b>{s.name}</b></Link><div className="pf-dim" style={{ fontSize: 11, whiteSpace: 'normal', maxWidth: 360 }}>{s.thesis.slice(0, 110)}</div></td><td>{s.universe.toUpperCase()}</td><td>{s.rebalance}</td><td>v{s.latest_version} ({s.versions})</td><td><ValidationBadge v={s.validation} /></td>
              {s.backtest ? <><td>{pct(s.backtest.total_return, 1, true)}</td><td>{pct(s.backtest.cagr, 1, true)}</td><td>{num(s.backtest.sharpe)}</td><td>{pct(s.backtest.max_drawdown, 1)}</td></> : <td colSpan={4} className="pf-dim">not backtested</td>}</tr>
          ))}</tbody></table></div></Card>
      )}
    </>
  )
}

function FactorSelect({ f, value, onChange }: { f: Factors; value: string; onChange: (v: string) => void }) {
  const groups = useMemo(() => { const g: Record<string, string[]> = {}; Object.entries(f.factors).forEach(([k, v]) => { (g[v.group] ??= []).push(k) }); return g }, [f])
  return <select className="pf-select" value={value} onChange={(e) => onChange(e.target.value)}>{Object.entries(groups).map(([g, ks]) => <optgroup key={g} label={g}>{ks.map((k) => <option key={k} value={k}>{f.factors[k].label}</option>)}</optgroup>)}</select>
}

function OperandEditor({ f, o, onChange }: { f: Factors; o: Rule['left']; onChange: (o: Rule['left']) => void }) {
  const isConst = o.factor == null
  const defs = o.factor ? f.factors[o.factor]?.params ?? {} : {}
  return (
    <div className="pf-row" style={{ gap: 6, flexWrap: 'nowrap' }}>
      <select className="pf-select" style={{ width: 90 }} value={isConst ? 'value' : 'factor'} onChange={(e) => onChange(e.target.value === 'value' ? { value: 0 } : { factor: 'price', params: {} })}><option value="factor">factor</option><option value="value">value</option></select>
      {isConst ? <input className="pf-input" style={{ width: 90 }} inputMode="decimal" value={o.value ?? ''} onChange={(e) => onChange({ value: Number(e.target.value.replace(/[^0-9.\-]/g, '')) })} /> : (
        <>
          <FactorSelect f={f} value={o.factor!} onChange={(v) => onChange({ factor: v, params: {} })} />
          {Object.entries(defs).map(([k, d]) => (
            <input key={k} className="pf-input" style={{ width: 70 }} title={k} placeholder={k} inputMode="decimal" value={typeof o.params?.[k] === 'object' ? `$${(o.params![k] as { $param: string }).$param}` : String(o.params?.[k] ?? d)}
              onChange={(e) => onChange({ ...o, params: { ...o.params, [k]: e.target.value.startsWith('$') ? { $param: e.target.value.slice(1) } : Number(e.target.value.replace(/[^0-9.]/g, '')) } })} />
          ))}
        </>
      )}
    </div>
  )
}

export function AlgoBuilder() {
  const navigate = useNavigate()
  const factors = useAsync(getFactors, [])
  const [text, setText] = useState('')
  const [parsed, setParsed] = useState<Parsed | null>(null)
  const [spec, setSpec] = useState<Spec>(BLANK)
  const [syms, setSyms] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const examples = ['Create a monthly momentum portfolio using the top 10 S&P 500 stocks.', 'Buy stocks with P/E below 20 and ROE above 15%.', 'Create a low-volatility Indian large-cap portfolio.', 'Select the 10 strongest stocks by 12-month momentum and rebalance monthly.']
  const f = factors.data

  const doParse = async (t = text) => {
    setBusy(true); setError(null)
    try {
      const p = await parseStrategy(t)
      setParsed(p)
      if (!p.unsupported.length) { setSpec({ ...BLANK, ...p.spec, costs: { ...BLANK.costs, ...(p.spec.costs ?? {}) } }); setSyms((p.spec.universe.symbols ?? []).join(', ')) }
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  const upd = (patch: Partial<Spec>) => setSpec((s) => ({ ...s, ...patch }))
  const save = async () => {
    setBusy(true); setError(null)
    try {
      const body: Spec = { ...spec, benchmark: spec.benchmark || null, universe: { ...spec.universe, symbols: spec.universe.kind === 'custom' ? syms.split(/[\s,;]+/).filter(Boolean).map((s) => s.toUpperCase()) : [] } }
      const created = await createStrategy(body, spec.name || 'Untitled strategy', spec.thesis || text)
      navigate(`/portfolio/algo/${created.id}`)
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  if (factors.loading) return <Loading what="Loading factor catalogue" />
  if (!f) return <ErrorBox message={factors.error ?? 'Unavailable'} />
  return (
    <>
      <h1 className="pf-h1">New strategy</h1>
      <p className="pf-sub">Describe a strategy in words and the AI converts it into explicit rules — it never adds a rule silently — or build the rules yourself below.</p>
      {error && <ErrorBox message={error} />}
      <Card title="AI strategy builder">
        <textarea className="pf-textarea" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Create a monthly momentum portfolio using the top 10 S&P 500 stocks." />
        <div className="pf-chips" style={{ marginTop: 8 }}>{examples.map((e) => <button key={e} className="pf-chip" onClick={() => { setText(e); void doParse(e) }}>{e}</button>)}</div>
        <button className="pf-btn primary" disabled={busy || text.trim().length < 3} onClick={() => doParse()}>Convert to rules</button>
        {parsed && (
          <div style={{ marginTop: 12 }}>
            {parsed.unsupported.map((u, i) => <div key={i} className="pf-gap"><b>Not understood</b> — {u}</div>)}
            {parsed.rules.length > 0 && (
              <div className="pf-grid2">
                <div><div className="pf-sent-label">Rules ({parsed.method === 'llm' ? 'AI classifier, validated' : 'rule-based parser'})</div><table className="pf-table"><tbody>{parsed.rules.map((r, i) => <tr key={i}><td><b>{r.rule}</b></td><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{r.text}</td></tr>)}</tbody></table></div>
                <div>
                  <div className="pf-sent-label">From your text</div>{parsed.stated.map((s, i) => <div key={i} style={{ fontSize: 12 }}><span className="pf-basis pf-basis-observed">stated</span> {s.field}: <b>{s.value}</b></div>)}
                  <div className="pf-sent-label" style={{ marginTop: 10 }}>Defaults the AI had to fill in — review each one</div>{parsed.defaults.map((d, i) => <div key={i} style={{ fontSize: 12, marginBottom: 4 }}><span className="pf-basis pf-basis-assumed">default</span> {d.field}: <b>{d.value}</b><div className="pf-dim">{d.reason}</div></div>)}
                </div>
              </div>
            )}
            {parsed.spec_error && <div className="pf-gap"><b>Rule check</b> — {parsed.spec_error}</div>}
          </div>
        )}
      </Card>

      <Card title="Visual strategy builder (every field editable)" className="pf-algo-builder">
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ flexBasis: '100%' }}><label>Name</label><input className="pf-input" value={spec.name} onChange={(e) => upd({ name: e.target.value })} /></div>
          <div className="pf-field"><label>Universe</label><select className="pf-select" value={spec.universe.kind} onChange={(e) => upd({ universe: { ...spec.universe, kind: e.target.value } })}>{f.universes.map((u) => <option key={u} value={u}>{u === 'custom' ? 'Custom universe' : u.toUpperCase()}</option>)}</select></div>
          {spec.universe.kind !== 'custom' && <div className="pf-field"><label>Limit constituents (speed)</label><input className="pf-input" inputMode="numeric" placeholder="all" value={spec.universe.limit ?? ''} onChange={(e) => upd({ universe: { ...spec.universe, limit: e.target.value ? Number(e.target.value) : null } })} /></div>}
          <div className="pf-field"><label>Benchmark</label><select className="pf-select" value={spec.benchmark ?? ''} onChange={(e) => upd({ benchmark: e.target.value || null })}>{BENCH.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
          <div className="pf-field"><label>Rebalance</label><select className="pf-select" value={spec.rebalance} onChange={(e) => upd({ rebalance: e.target.value })}>{f.rebalance.map((r) => <option key={r}>{r}</option>)}</select></div>
          {spec.rebalance === 'custom' && <div className="pf-field"><label>Every N trading days</label><input className="pf-input" inputMode="numeric" value={spec.custom_days ?? ''} onChange={(e) => upd({ custom_days: Number(e.target.value) || null })} /></div>}
        </div>
        {spec.universe.kind === 'custom' && <div className="pf-field" style={{ marginTop: 8 }}><label>Symbols (comma separated)</label><textarea className="pf-textarea" rows={2} value={syms} onChange={(e) => setSyms(e.target.value)} placeholder="AAPL, MSFT, AMZN, GOOGL, META, NVDA" /></div>}
        {spec.universe.kind !== 'custom' && <p className="pf-note">Index universes use TODAY’s constituents: the backtest will carry the survivorship-bias limitation notice. Point-in-time membership can be supplied via the API.</p>}

        <div className="pf-sent-label" style={{ marginTop: 14 }}>Filters</div>
        {spec.filters.map((r, i) => (
          <div key={i} className="pf-row" style={{ marginBottom: 6, flexWrap: 'nowrap', overflowX: 'auto' }}>
            <OperandEditor f={f} o={r.left} onChange={(o) => upd({ filters: spec.filters.map((x, j) => (j === i ? { ...x, left: o } : x)) })} />
            <select className="pf-select" style={{ width: 120 }} value={r.op} onChange={(e) => upd({ filters: spec.filters.map((x, j) => (j === i ? { ...x, op: e.target.value } : x)) })}>{f.operators.map((o) => <option key={o}>{o}</option>)}</select>
            <OperandEditor f={f} o={r.right} onChange={(o) => upd({ filters: spec.filters.map((x, j) => (j === i ? { ...x, right: o } : x)) })} />
            <button className="pf-btn sm danger" onClick={() => upd({ filters: spec.filters.filter((_, j) => j !== i) })}>×</button>
          </div>
        ))}
        <div className="pf-row"><button className="pf-btn sm" onClick={() => upd({ filters: [...spec.filters, { left: { factor: 'price', params: {} }, op: '>', right: { factor: 'sma', params: { window: 200 } } }] })}>+ Add filter rule</button>
          {spec.filters.length > 1 && <select className="pf-select" style={{ width: 90 }} value={spec.filter_logic} onChange={(e) => upd({ filter_logic: e.target.value as 'AND' | 'OR' })}><option>AND</option><option>OR</option></select>}</div>

        <div className="pf-sent-label" style={{ marginTop: 14 }}>Ranking, selection and weighting</div>
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}><input type="checkbox" checked={!!spec.rank} onChange={(e) => upd({ rank: e.target.checked ? { factor: 'momentum', params: { window: 126 }, direction: 'desc' } : null })} />Rank by</label>
          {spec.rank && <><FactorSelect f={f} value={spec.rank.factor} onChange={(v) => upd({ rank: { ...spec.rank!, factor: v, params: {} } })} />
            {Object.entries(f.factors[spec.rank.factor]?.params ?? {}).map(([k, d]) => <input key={k} className="pf-input" style={{ width: 80 }} title={k} placeholder={k} inputMode="decimal" value={String(spec.rank!.params[k] ?? d)} onChange={(e) => upd({ rank: { ...spec.rank!, params: { ...spec.rank!.params, [k]: Number(e.target.value.replace(/[^0-9.]/g, '')) } } })} />)}
            <select className="pf-select" style={{ width: 130 }} value={spec.rank.direction} onChange={(e) => upd({ rank: { ...spec.rank!, direction: e.target.value as 'asc' | 'desc' } })}><option value="desc">highest first</option><option value="asc">lowest first</option></select></>}
          <div className="pf-field" style={{ maxWidth: 120 }}><label>Top N (blank = all passing)</label><input className="pf-input" inputMode="numeric" value={spec.top_n ?? ''} onChange={(e) => upd({ top_n: e.target.value ? Number(e.target.value) : null })} /></div>
          <div className="pf-field" style={{ maxWidth: 180 }}><label>Weighting</label><select className="pf-select" value={spec.weighting} onChange={(e) => upd({ weighting: e.target.value })}>{f.weightings.map((w) => <option key={w} value={w}>{w.replace('_', ' ')}</option>)}</select></div>
        </div>

        <div className="pf-sent-label" style={{ marginTop: 14 }}>Transaction costs (basis points)</div>
        <div className="pf-row">{(['commission_bps', 'spread_bps', 'slippage_bps', 'exchange_fee_bps', 'tax_bps'] as const).map((k) => (
          <div key={k} className="pf-field" style={{ maxWidth: 140 }}><label>{k.replace('_bps', '').replace('_', ' ')}</label><input className="pf-input" inputMode="decimal" value={spec.costs[k]} onChange={(e) => upd({ costs: { ...spec.costs, [k]: Number(e.target.value.replace(/[^0-9.]/g, '')) } })} /></div>))}</div>
        <p className="pf-note">{f.execution} Gross return − costs = net return is shown on every backtest.</p>

        <div className="pf-field" style={{ marginTop: 10 }}><label>Strategy thesis</label><textarea className="pf-textarea" rows={2} value={spec.thesis} onChange={(e) => upd({ thesis: e.target.value })} placeholder="Why should this work?" /></div>
        <div className="pf-row" style={{ marginTop: 10 }}><button className="pf-btn primary" disabled={busy || !spec.name.trim()} onClick={save}>Save strategy (version 1)</button><Link className="pf-btn" to="/portfolio/algo">Cancel</Link></div>
      </Card>
    </>
  )
}

export function AlgoCompare() {
  const list = useAsync(listStrategies, [])
  const [picked, setPicked] = useState<number[]>([])
  const [data, setData] = useState<Compare | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (list.data && picked.length === 0) setPicked(list.data.strategies.filter((s) => s.backtest).slice(0, 3).map((s) => s.backtest!.run_id)) }, [list.data, picked.length])
  const run = async () => { setBusy(true); setError(null); try { setData(await compareRuns(picked)) } catch (e) { setError(errorMessage(e)); setData(null) } finally { setBusy(false) } }
  const names = data ? Object.keys(data.equity) : []
  const years = data ? Array.from(new Set(Object.values(data.annual_returns).flatMap((a) => Object.keys(a)))).sort() : []
  return (
    <>
      <h1 className="pf-h1">Strategy comparison</h1>
      <p className="pf-sub">Completed backtests aligned to their common window, with buy &amp; hold and the benchmark. Strategy figures are net of costs.</p>
      {error && <ErrorBox message={error} />}
      <Card title="Select backtests">
        {list.loading ? <Loading /> : <div className="pf-row">{list.data!.strategies.filter((s) => s.backtest).map((s) => <button key={s.id} className={`pf-btn ${picked.includes(s.backtest!.run_id) ? 'on' : ''}`} onClick={() => setPicked((p) => p.includes(s.backtest!.run_id) ? p.filter((x) => x !== s.backtest!.run_id) : [...p, s.backtest!.run_id])}>{picked.includes(s.backtest!.run_id) ? '✓ ' : ''}{s.name} v{s.latest_version}</button>)}
          {list.data!.strategies.every((s) => !s.backtest) && <span className="pf-dim">Run a backtest on at least one strategy first.</span>}</div>}
        <button className="pf-btn primary" style={{ marginTop: 10 }} disabled={busy || picked.length < 1} onClick={run}>{busy ? 'Comparing…' : 'Compare'}</button>
      </Card>
      {data && (
        <>
          <p className="pf-note">Common window {data.window[0]} → {data.window[1]}. {data.note}</p>
          {data.notes.map((n, i) => <div key={i} className="pf-gap">{n}</div>)}
          <div className="pf-grid2" style={{ marginTop: 10 }}>
            <Card title="Equity curves (rebased to 100)"><LineChart dates={data.dates} format={(v) => v.toFixed(0)} baseline={100} series={names.map((n, i) => ({ name: n, values: data.equity[n], color: PALETTE[i % PALETTE.length] }))} /></Card>
            <Card title="Drawdowns"><LineChart dates={data.dates} format={(v) => pct(v, 0)} series={names.map((n, i) => ({ name: n, values: data.drawdown[n], color: PALETTE[i % PALETTE.length] }))} /></Card>
            <Card title="Rolling Sharpe (126 days)"><LineChart dates={data.dates} format={(v) => v.toFixed(1)} baseline={0} series={Object.keys(data.rolling_sharpe).map((n, i) => ({ name: n, values: data.rolling_sharpe[n], color: PALETTE[i % PALETTE.length] }))} /></Card>
            <Card title="Annual returns"><ColumnChart labels={years} format={(v) => pct(v, 0)} series={Object.keys(data.annual_returns).map((n, i) => ({ name: n, values: years.map((y) => data.annual_returns[n][y] ?? null), color: PALETTE[i % PALETTE.length] }))} /></Card>
          </div>
          <Card title="Metrics (risk / return, turnover)"><div className="pf-scroll"><table className="pf-table"><thead><tr><th>Series</th><th>Total return</th><th>CAGR</th><th>Volatility</th><th>Sharpe</th><th>Max DD</th><th>Turnover (ann.)</th><th>Costs / capital</th></tr></thead>
            <tbody>{data.table.map((r) => <tr key={r.label}><td><b>{r.label}</b></td><td>{pct(r.total_return, 1, true)}</td><td>{pct(r.cagr, 1, true)}</td><td>{pct(r.volatility, 1)}</td><td>{num(r.sharpe)}</td><td>{pct(r.max_drawdown, 1)}</td><td>{r.turnover == null ? 'n/a' : pct(r.turnover, 0)}</td><td>{r.costs_pct == null ? 'n/a' : pct(r.costs_pct, 2)}</td></tr>)}</tbody></table></div></Card>
        </>
      )}
    </>
  )
}
