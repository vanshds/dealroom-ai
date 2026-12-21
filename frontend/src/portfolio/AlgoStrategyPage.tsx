import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { errorMessage } from '../lib/api/portfolio'
import {
  askAnalyst, createPaper, getPaper, getRun, getStrategy, newVersion, startRun, strategyReportUrl, type AnalystReply, type BacktestResult, type MonteCarlo, type OptimResult, type PaperState, type Regimes, type Robustness, type Run,
  type Spec, type StrategyView, type WalkForward,
} from '../lib/api/portfolioAlgo'
import { ColumnChart, HBars, HeatGrid, LineChart } from './charts'
import { fdate, money, num, pct, PALETTE, tone } from './format'
import { Card, ErrorBox, Kpi, Loading, useAsync } from './ui'
import { LearnStrip, ValidationPanel } from './AlgoLearn'
import { OnPortfolioTab } from './AlgoOnPortfolio'

const TABS = ['Rules', 'Backtest', 'Walk-forward', 'Robustness', 'Optimization', 'Monte Carlo', 'Regimes', 'On my portfolio', 'Paper trading', 'Analyst', 'Report'] as const
type Tab = (typeof TABS)[number]
const ACTION_TAB: Record<string, Tab> = { backtest: 'Backtest', walkforward: 'Walk-forward', robustness: 'Robustness', montecarlo: 'Monte Carlo' }

/** Starts a run and polls until it finishes. The previous completed result for this version is loaded so results persist across visits. */
function useRunner(strategyId: number, version: number, kind: string, existing?: Run) {
  const [run, setRun] = useState<Run | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const poll = useCallback((id: number) => {
    window.clearTimeout(timer.current)
    getRun(id).then((r) => { setRun(r); if (r.status === 'queued' || r.status === 'running') timer.current = window.setTimeout(() => poll(id), 1800) }).catch((e) => setError(errorMessage(e)))
  }, [])
  useEffect(() => { if (existing && !run) poll(existing.id); return () => window.clearTimeout(timer.current) }, [existing, run, poll])
  const start = async (params: Record<string, unknown>) => {
    setError(null)
    try { const r = await startRun(strategyId, kind, params, version); setRun(r); poll(r.id) } catch (e) { setError(errorMessage(e)) }
  }
  return { run, error, start, busy: run?.status === 'queued' || run?.status === 'running' }
}

function RunStatus({ r, error }: { r: Run | null; error: string | null }) {
  if (error) return <ErrorBox message={error} />
  if (!r) return null
  if (r.status === 'failed') return <ErrorBox message={`Run failed: ${r.error}`} />
  if (r.status !== 'completed') return <Loading what="Running — the first run for a universe downloads and caches market data and can take a while" />
  return <LearnStrip runId={r.id} kind={r.kind} />
}

const latest = (v: StrategyView['versions'][number], kind: string) => v.runs.find((r) => r.kind === kind && r.status !== 'failed')

function Notes({ notes, survivorship }: { notes?: string[]; survivorship?: string | null }) {
  return <>{survivorship && <div className="pf-banner"><b>{survivorship}</b></div>}{(notes ?? []).map((n, i) => <div key={i} className="pf-gap">{n}</div>)}</>
}

function BacktestTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [capital, setCapital] = useState('100000')
  const { run, error, start: go, busy } = useRunner(s.id, v.version, 'backtest', latest(v, 'backtest'))
  const r = run?.status === 'completed' ? (run.result as unknown as BacktestResult) : null
  const m = r?.metrics
  return (
    <>
      <Card title="Backtest settings">
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field"><label>Start date (blank = 5 years ago)</label><input className="pf-input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></div>
          <div className="pf-field"><label>End date (blank = latest)</label><input className="pf-input" type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></div>
          <div className="pf-field"><label>Initial capital</label><input className="pf-input" inputMode="decimal" value={capital} onChange={(e) => setCapital(e.target.value.replace(/[^0-9.]/g, ''))} /></div>
          <button className="pf-btn primary" disabled={busy} onClick={() => go({ start: start || undefined, end: end || undefined, capital: Number(capital) || 100000 })}>{busy ? 'Running…' : 'Run backtest'}</button>
        </div>
        <p className="pf-note">Rules, costs, rebalance frequency and slippage come from this version’s rules. Signals use closed prices; trades execute at the next trading day’s close.</p>
      </Card>
      <RunStatus r={run} error={error} />
      {r && m && (
        <>
          <Notes notes={r.data_notes} survivorship={r.methodology.survivorship} />
          <div className="pf-kpis">
            <Kpi label="Initial capital" value={money(m.initial_capital, 'USD')} /><Kpi label="Final value" value={money(m.final_value, 'USD')} sub={`${fdate(r.effective_start)} → ${fdate(r.end)}`} />
            <Kpi label="Total return" value={pct(m.total_return, 1, true)} tone={tone(m.total_return)} /><Kpi label="CAGR" value={pct(m.cagr.value, 1, true)} sub={m.cagr.reason ?? ''} />
            <Kpi label="Volatility" value={pct(m.volatility.value, 1)} /><Kpi label="Sharpe" value={num(m.sharpe.value)} /><Kpi label="Sortino" value={num(m.sortino.value)} /><Kpi label="Max drawdown" value={pct(m.max_drawdown.value, 1)} />
            <Kpi label="Calmar" value={num(m.calmar.value)} /><Kpi label="Beta" value={num(m.beta?.value)} sub={m.beta?.value == null ? m.beta?.reason ?? '' : ''} /><Kpi label="Tracking error" value={pct(m.tracking_error?.value, 1)} />
            <Kpi label="Information ratio" value={num(m.information_ratio?.value)} sub={m.information_ratio?.value == null ? m.information_ratio?.reason ?? '' : ''} /><Kpi label="Turnover (annual)" value={m.turnover_annualized == null ? 'n/a' : pct(m.turnover_annualized, 0)} />
            <Kpi label="Transaction costs" value={money(m.total_costs, 'USD')} sub={pct(m.costs_pct_of_capital, 2) + ' of capital'} /><Kpi label="Benchmark return" value={m.benchmark_return == null ? 'n/a' : pct(m.benchmark_return, 1, true)} />
          </div>
          {r.cost_attribution && (
            <Card title="Gross return − costs = net return"><div className="pf-scroll"><table className="pf-table"><thead><tr><th /><th>Return</th><th>Value</th></tr></thead><tbody>
              <tr><td>Gross return</td><td>{pct(r.cost_attribution.gross_return, 1, true)}</td><td>{money(r.cost_attribution.gross_final_value, 'USD')}</td></tr>
              <tr><td>− Costs (commission, spread, slippage, fees, tax)</td><td className="pf-neg">{pct(-r.cost_attribution.costs_drag, 1)}</td><td>{money(r.cost_attribution.total_costs, 'USD')}</td></tr>
              <tr style={{ fontWeight: 600 }}><td>= Net return</td><td>{pct(r.cost_attribution.net_return, 1, true)}</td><td>{money(r.cost_attribution.net_final_value, 'USD')}</td></tr></tbody></table></div></Card>
          )}
          <div className="pf-grid2">
            <Card title="Equity curve vs benchmark (net of costs)"><LineChart dates={r.series.dates} format={(x) => money(x, 'USD')} baseline={m.initial_capital} area series={[{ name: 'Strategy (net)', values: r.series.equity, color: PALETTE[0] }, ...(r.series.benchmark ? [{ name: 'Benchmark', values: r.series.benchmark, color: PALETTE[1] }] : [])]} /></Card>
            <Card title="Drawdown"><LineChart dates={r.series.dates} format={(x) => pct(x, 0)} area series={[{ name: 'Drawdown', values: r.series.drawdown, color: '#e8788c' }]} /></Card>
            <Card title="Rolling Sharpe (126 days)"><LineChart dates={r.series.dates} format={(x) => x.toFixed(1)} baseline={0} series={[{ name: 'Rolling Sharpe', values: r.series.rolling_sharpe, color: PALETTE[2] }]} /></Card>
            <Card title="Rolling volatility (63 days)"><LineChart dates={r.series.dates} format={(x) => pct(x, 0)} series={[{ name: 'Rolling volatility', values: r.series.rolling_volatility, color: PALETTE[3] }]} /></Card>
            <Card title="Annual returns"><ColumnChart labels={Object.keys(r.annual_returns)} format={(x) => pct(x, 0)} series={[{ name: 'Return', values: Object.values(r.annual_returns) }]} /></Card>
            <Card title="Turnover per rebalance"><ColumnChart labels={r.rebalances.map((x) => x.execution_date.slice(2, 7))} format={(x) => pct(x, 0)} height={180} series={[{ name: 'Turnover', values: r.rebalances.map((x) => x.turnover), color: PALETTE[4] }]} /></Card>
            <Card title="Latest portfolio weights"><HBars rows={Object.entries(r.rebalances[r.rebalances.length - 1]?.weights ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 15).map(([k, w]) => ({ name: k, value: w }))} format={(x) => pct(x, 1)} /></Card>
            <Card title="Sector exposure (latest rebalance)"><HBars rows={Object.entries(r.sector_exposure[r.sector_exposure.length - 1]?.exposure ?? {}).sort((a, b) => b[1] - a[1]).map(([k, w]) => ({ name: k, value: w }))} format={(x) => pct(x, 0)} /></Card>
          </div>
          <Card title="Contribution to return (profit / loss by holding)"><HBars rows={Object.entries(r.contribution).sort((a, b) => a[1] - b[1]).slice(0, 12).concat(Object.entries(r.contribution).sort((a, b) => b[1] - a[1]).slice(0, 8)).filter((x, i, a) => a.findIndex((y) => y[0] === x[0]) === i).map(([k, x]) => ({ name: k, value: x }))} format={(x) => money(x, 'USD')} /></Card>
          <Card title="Rebalance history"><div className="pf-scroll" style={{ maxHeight: 320 }}><table className="pf-table"><thead><tr><th>Decision</th><th>Executed</th><th>Holdings</th><th>Turnover</th><th>Cost</th><th>Target weights</th></tr></thead>
            <tbody>{r.rebalances.slice().reverse().slice(0, 60).map((x) => <tr key={x.execution_date}><td>{fdate(x.decision_date)}</td><td>{fdate(x.execution_date)}</td><td>{x.holdings}</td><td>{pct(x.turnover, 0)}</td><td>{money(x.cost, 'USD')}</td><td style={{ textAlign: 'left', whiteSpace: 'normal', fontSize: 11 }}>{Object.entries(x.weights).slice(0, 8).map(([k, w]) => `${k} ${pct(w, 0)}`).join(' · ')}</td></tr>)}</tbody></table></div></Card>
          <p className="pf-note">{r.methodology.execution} {r.methodology.costs}</p>
        </>
      )}
    </>
  )
}

function WalkForwardTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const [train, setTrain] = useState('3')
  const [test, setTest] = useState('1')
  const [from, setFrom] = useState('')
  const { run, error, start, busy } = useRunner(s.id, v.version, 'walkforward', latest(v, 'walkforward'))
  const r = run?.status === 'completed' ? (run.result as unknown as WalkForward) : null
  return (
    <>
      <Card title="Walk-forward validation">
        <p style={{ marginTop: 0 }}>Train on a window, then test on the next unseen window; roll forward. Parameters (if the strategy has a grid) are chosen in-sample only.</p>
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ maxWidth: 140 }}><label>Train years</label><input className="pf-input" value={train} onChange={(e) => setTrain(e.target.value.replace(/\D/g, ''))} /></div>
          <div className="pf-field" style={{ maxWidth: 140 }}><label>Test years</label><input className="pf-input" value={test} onChange={(e) => setTest(e.target.value.replace(/\D/g, ''))} /></div>
          <div className="pf-field" style={{ maxWidth: 200 }}><label>History start (blank = 10 years)</label><input className="pf-input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
          <button className="pf-btn primary" disabled={busy} onClick={() => start({ train_years: Number(train) || 3, test_years: Number(test) || 1, start: from || undefined })}>{busy ? 'Running…' : 'Run walk-forward'}</button>
        </div>
      </Card>
      <RunStatus r={run} error={error} />
      {r && (
        <>
          {r.summary.flag && <div className="pf-banner"><b>Degradation visible.</b> {r.summary.flag}</div>}
          <div className="pf-kpis">
            <Kpi label="CAGR in → out of sample" value={`${pct(r.summary.cagr.in_sample, 1)} → ${pct(r.summary.cagr.out_of_sample, 1)}`} sub={`change ${pct(r.summary.cagr.degradation, 1, true)}`} />
            <Kpi label="Sharpe in → out" value={`${num(r.summary.sharpe.in_sample)} → ${num(r.summary.sharpe.out_of_sample)}`} sub={r.summary.sharpe_retention != null ? `${(r.summary.sharpe_retention * 100).toFixed(0)}% retained` : ''} />
            <Kpi label="Volatility in → out" value={`${pct(r.summary.volatility.in_sample, 1)} → ${pct(r.summary.volatility.out_of_sample, 1)}`} /><Kpi label="Max drawdown in → out" value={`${pct(r.summary.max_drawdown.in_sample, 1)} → ${pct(r.summary.max_drawdown.out_of_sample, 1)}`} />
          </div>
          <Card title="Windows"><div className="pf-scroll"><table className="pf-table"><thead><tr><th>Train</th><th>Test</th><th>Chosen params</th><th>IN-SAMPLE CAGR</th><th>OUT-OF-SAMPLE CAGR</th><th>IN Sharpe</th><th>OUT Sharpe</th><th>IN max DD</th><th>OUT max DD</th></tr></thead>
            <tbody>{r.rows.map((x, i) => x.skipped && !x.in_sample ? <tr key={i}><td>{x.train.map((d) => d.slice(0, 4)).join('–')}</td><td>{x.test.map((d) => d.slice(0, 4)).join('–')}</td><td colSpan={7} className="pf-dim">{x.skipped}</td></tr> : (
              <tr key={i}><td>{x.train.map((d) => d.slice(0, 7)).join(' → ')}</td><td>{x.test.map((d) => d.slice(0, 7)).join(' → ')}</td><td>{Object.entries(x.chosen_params ?? {}).map(([k, val]) => `${k}=${val}`).join(', ') || '—'}</td>
                <td>{pct(x.in_sample?.cagr, 1, true)}</td><td className={tone(x.out_of_sample?.cagr)}>{pct(x.out_of_sample?.cagr, 1, true)}</td><td>{num(x.in_sample?.sharpe)}</td><td>{num(x.out_of_sample?.sharpe)}</td><td>{pct(x.in_sample?.max_drawdown, 1)}</td><td>{pct(x.out_of_sample?.max_drawdown, 1)}</td></tr>))}</tbody></table></div>
            <p className="pf-note">{r.selection}</p></Card>
        </>
      )}
    </>
  )
}

function RobustnessTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const grid = Object.keys(v.spec.param_grid ?? {})
  const [x, setX] = useState(grid[grid.length - 1] ?? '')
  const [y, setY] = useState(grid.length > 1 ? grid[0] : '')
  const { run, error, start, busy } = useRunner(s.id, v.version, 'robustness', latest(v, 'robustness'))
  const r = run?.status === 'completed' ? (run.result as unknown as Robustness) : null
  if (!grid.length) return <div className="pf-gap"><b>No parameter grid</b> — this version has no parameters to vary. Add parameters and ranges in the Rules tab (saved as a new version), for example fast=20 with grid 10, 20, 40.</div>
  return (
    <>
      <Card title="Parameter robustness">
        <p style={{ marginTop: 0 }}>Runs the strategy across the whole parameter grid, then looks for stable plateaus versus fragile peaks. It never simply picks the highest result.</p>
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field"><label>X parameter</label><select className="pf-select" value={x} onChange={(e) => setX(e.target.value)}>{grid.map((g) => <option key={g}>{g}</option>)}</select></div>
          <div className="pf-field"><label>Y parameter</label><select className="pf-select" value={y} onChange={(e) => setY(e.target.value)}><option value="">(none)</option>{grid.filter((g) => g !== x).map((g) => <option key={g}>{g}</option>)}</select></div>
          <button className="pf-btn primary" disabled={busy} onClick={() => start({ x_param: x, y_param: y || undefined, metric: 'sharpe' })}>{busy ? 'Running…' : 'Run robustness grid'}</button>
        </div>
      </Card>
      <RunStatus r={run} error={error} />
      {r && (!r.available ? <div className="pf-gap"><b>Unavailable</b> — {r.reason}</div> : (
        <>
          <Card title={`Sharpe by ${r.x_param}${r.y_param ? ` × ${r.y_param}` : ''}`}>
            <HeatGrid xs={r.x_values} ys={r.y_values} grid={r.grid} stable={r.stable_region} best={r.best_cell} recommended={r.recommended_cell} format={(n) => n.toFixed(2)} xLabel={r.x_param} yLabel={r.y_param ?? undefined} />
            <p className="pf-note">▲ highest result · blue ring = recommended centre of the most stable region · green outline = stable plateau.</p>
          </Card>
          <div className={`pf-banner`} style={r.overfitting_flags?.length ? undefined : { borderColor: 'var(--pf-line)', background: 'var(--pf-panel)', color: 'var(--pf-dim)' }}>
            {r.fragile_peak ? <b>Fragile peak. </b> : <b>No fragile peak. </b>}{r.overfitting_flags?.length ? r.overfitting_flags.join(' ') : 'No overfitting flag was raised.'} {r.recommended_cell?.why} {r.positive_share != null && `${(r.positive_share * 100).toFixed(0)}% of combinations had a positive Sharpe.`}
          </div>
        </>
      ))}
    </>
  )
}

function OptimizationTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const all = ['equal', 'min_variance', 'mean_variance', 'max_sharpe', 'risk_parity', 'hrp', 'black_litterman']
  const [methods, setMethods] = useState<string[]>(['equal', 'min_variance', 'max_sharpe', 'risk_parity', 'hrp'])
  const { run, error, start, busy } = useRunner(s.id, v.version, 'optimization', latest(v, 'optimization'))
  const res = run?.status === 'completed' ? (run.result as unknown as { assets: string[]; results: OptimResult[]; label_note: string }) : null
  return (
    <>
      <Card title="Portfolio optimisation (of the strategy's latest holdings)">
        <div className="pf-row">{all.map((m) => <label key={m} style={{ display: 'flex', gap: 6, alignItems: 'center' }}><input type="checkbox" checked={methods.includes(m)} onChange={(e) => setMethods(e.target.checked ? [...methods, m] : methods.filter((x) => x !== m))} />{m.replace('_', ' ')}</label>)}</div>
        <button className="pf-btn primary" style={{ marginTop: 10 }} disabled={busy || !methods.length} onClick={() => start({ methods })}>{busy ? 'Running…' : 'Optimise'}</button>
        <p className="pf-note">Uses the holdings from the latest completed backtest (or the first universe names). To optimise one of your own portfolios, use its Metrics tab.</p>
      </Card>
      <RunStatus r={run} error={error} />
      {res && (
        <>
          <div className="pf-banner"><b>MODEL RESULT.</b> {res.label_note}</div>
          <Card title="Comparison"><div className="pf-scroll"><table className="pf-table"><thead><tr><th>Method</th><th>Expected return*</th><th>Volatility</th><th>Sharpe</th><th>Sortino</th><th>Max drawdown</th><th>Effective holdings</th></tr></thead>
            <tbody>{res.results.map((o) => <tr key={o.method}><td><b>{o.label}</b></td><td>{pct(o.optimized.expected_return, 1)}</td><td>{pct(o.optimized.volatility, 1)}</td><td>{num(o.optimized.sharpe)}</td><td>{num(o.optimized.sortino)}</td><td>{pct(o.optimized.max_drawdown, 1)}</td><td>{num((o.optimized as unknown as { effective_holdings: number }).effective_holdings, 1)}</td></tr>)}</tbody></table></div>
            <p className="pf-note">* Historical mean return (annualised): an estimate, not a forecast.</p></Card>
          <div className="pf-grid2">{res.results.map((o) => (
            <Card key={o.method} title={`${o.label} — weights`}><HBars rows={Object.entries(o.weights).sort((a, b) => b[1] - a[1]).map(([k, w]) => ({ name: k, value: w }))} format={(x) => pct(x, 1)} />
              <div className="pf-sent-label" style={{ marginTop: 8 }}>Risk contribution</div><HBars rows={Object.entries(o.optimized.risk_contribution).sort((a, b) => b[1] - a[1]).map(([k, w]) => ({ name: k, value: w, color: 'var(--pf-warn)' }))} format={(x) => pct(x, 0)} />
              {(o.views_note || o.prior_note) && <p className="pf-note">{o.views_note} {o.prior_note}</p>}</Card>))}</div>
        </>
      )}
    </>
  )
}

function MonteCarloTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const [horizon, setHorizon] = useState('252')
  const { run, error, start, busy } = useRunner(s.id, v.version, 'montecarlo', latest(v, 'montecarlo'))
  const r = run?.status === 'completed' ? (run.result as unknown as MonteCarlo) : null
  const mid = r ? r.histogram.edges.slice(0, -1).map((e, i) => money((e + r.histogram.edges[i + 1]) / 2, 'USD')) : []
  return (
    <>
      <Card title="Monte Carlo"><div className="pf-row" style={{ alignItems: 'flex-end' }}>
        <div className="pf-field" style={{ maxWidth: 160 }}><label>Horizon (trading days)</label><input className="pf-input" value={horizon} onChange={(e) => setHorizon(e.target.value.replace(/\D/g, ''))} /></div>
        <button className="pf-btn primary" disabled={busy} onClick={() => start({ horizon_days: Number(horizon) || 252, paths: 3000, start: undefined })}>{busy ? 'Running…' : 'Run simulation'}</button></div></Card>
      <RunStatus r={run} error={error} />
      {r && (
        <>
          <div className="pf-banner"><b>{r.label}</b> {r.method}</div>
          <Card title="Distribution of outcomes"><div className="pf-scroll"><table className="pf-table"><thead><tr><th /><th>5th</th><th>25th</th><th>Median</th><th>75th</th><th>95th</th></tr></thead><tbody>
            <tr><td>Final value</td>{['p5', 'p25', 'p50', 'p75', 'p95'].map((k) => <td key={k}>{money(r.final_value[k], 'USD')}</td>)}</tr>
            <tr><td>CAGR</td>{['p5', 'p25', 'p50', 'p75', 'p95'].map((k) => <td key={k}>{pct(r.cagr[k], 1, true)}</td>)}</tr>
            <tr><td>Max drawdown</td>{['p5', 'p25', 'p50', 'p75', 'p95'].map((k) => <td key={k}>{pct(r.max_drawdown[k], 1)}</td>)}</tr></tbody></table></div>
            <ColumnChart labels={mid.filter((_, i) => i % 3 === 0)} series={[{ name: 'Paths', values: r.histogram.counts.filter((_, i) => i % 3 === 0) }]} format={(x) => x.toFixed(0)} height={160} />
            <p className="pf-note">Probability of ending below the starting capital: {pct(r.probability_of_loss, 0)} · of a drawdown deeper than 20%: {pct(r.probability_drawdown_over_20, 0)}. {r.caveat}</p></Card>
        </>
      )}
    </>
  )
}

function RegimesTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const { run, error, start, busy } = useRunner(s.id, v.version, 'regime', latest(v, 'regime'))
  const r = run?.status === 'completed' ? (run.result as unknown as Regimes) : null
  return (
    <>
      <Card title="Regime analysis"><button className="pf-btn primary" disabled={busy} onClick={() => start({})}>{busy ? 'Running…' : 'Analyse regimes'}</button><p className="pf-note">Compares the strategy with its benchmark in bull / bear, high / low volatility, rising / falling rates and recession-like periods.</p></Card>
      <RunStatus r={run} error={error} />
      {r && (
        <Card title="Strategy vs benchmark by regime">
          {r.notes.map((n, i) => <div key={i} className="pf-gap">{n}</div>)}
          <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Regime</th><th>Days</th><th>Strategy (ann.)</th><th>Volatility</th><th>Sharpe</th><th>Hit rate</th><th>Benchmark (ann.)</th><th>Relative</th></tr></thead>
            <tbody>{r.rows.map((x) => x.available ? <tr key={x.regime}><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{x.regime}{x.regime === r.weakest_regime_vs_benchmark && <span className="pf-tag"> WEAKEST</span>}</td><td>{x.days}</td><td className={tone(x.strategy!.annualized_return)}>{pct(x.strategy!.annualized_return, 1, true)}</td><td>{pct(x.strategy!.volatility, 1)}</td><td>{num(x.strategy!.sharpe)}</td><td>{pct(x.strategy!.hit_rate, 0)}</td><td>{pct(x.benchmark!.annualized_return, 1, true)}</td><td className={tone(x.relative_annualized)}>{pct(x.relative_annualized, 1, true)}</td></tr>
              : <tr key={x.regime}><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{x.regime}</td><td>{x.days}</td><td colSpan={6} className="pf-dim">{x.reason}</td></tr>)}</tbody></table></div>
          <p className="pf-note">{r.definitions}</p>
        </Card>
      )}
    </>
  )
}

function PaperTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const [capital, setCapital] = useState('100000')
  const [sel, setSel] = useState<number | null>(s.paper[0]?.id ?? null)
  const [err, setErr] = useState<string | null>(null)
  const [accounts, setAccounts] = useState(s.paper)
  const state = useAsync<PaperState | null>(() => (sel ? getPaper(sel) : Promise.resolve(null)), [sel])
  const create = async () => { setErr(null); try { const p = await createPaper(s.id, Number(capital), v.version); setAccounts([p, ...accounts]); setSel(p.id) } catch (e) { setErr(errorMessage(e)) } }
  const d = state.data
  return (
    <>
      <div className="pf-banner" style={{ borderColor: '#f3d9a4' }}><b>PAPER TRADING — NOT REAL MONEY.</b> Virtual capital only. No orders are ever sent to a broker; execution is simulated at the next close with this version’s costs.</div>
      <Card title="Start a paper account">
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ maxWidth: 180 }}><label>Virtual capital</label><input className="pf-input" value={capital} onChange={(e) => setCapital(e.target.value.replace(/[^0-9.]/g, ''))} /></div>
          <button className="pf-btn primary" disabled={!v.validation.validated} title={v.validation.validated ? '' : v.validation.headline} onClick={create}>Start today with version {v.version}</button>
          {accounts.map((a) => <button key={a.id} className={`pf-btn sm ${sel === a.id ? 'on' : ''}`} onClick={() => setSel(a.id)}>#{a.id} · {money(a.capital, 'USD')} · {fdate(a.start_date)}</button>)}
        </div>
        {err && <ErrorBox message={err} />}
        <p className="pf-note">{v.validation.validated ? 'This version passed validation (no overfitting red flag found).' : `Locked: ${v.validation.headline} Finish the checks at the top of this page first.`}</p>
      </Card>
      {state.loading && sel && <Loading what="Loading paper account" />}
      {state.error && <ErrorBox message={state.error} />}
      {d && (
        <>
          <div className="pf-tag mock" style={{ marginBottom: 8 }}>{d.label}</div>
          {d.validation.overfitting_flag && <div className="pf-banner">Validation warning: {d.validation.overfitting_flag}</div>}
          {d.state === 'PENDING' ? <div className="pf-gap"><b>Pending first execution</b> — {d.message} {d.pending_note}{d.target_weights && <div>Current target weights from the latest close: {Object.entries(d.target_weights).map(([k, w]) => `${k} ${pct(w, 0)}`).join(' · ')}</div>}</div> : (
            <>
              <div className="pf-kpis"><Kpi label="Current value" value={money(d.current_value, 'USD')} sub={`as of ${fdate(d.as_of)}`} /><Kpi label="Daily P&L" value={money(d.daily_pnl, 'USD')} tone={tone(d.daily_pnl)} sub={pct(d.daily_pnl_pct, 2, true)} />
                <Kpi label="Total P&L" value={money(d.total_pnl, 'USD')} tone={tone(d.total_pnl)} sub={pct(d.total_return, 2, true)} /><Kpi label="Drawdown (max)" value={pct(d.max_drawdown, 1)} /><Kpi label="Turnover (annual)" value={d.turnover_annualized == null ? 'n/a' : pct(d.turnover_annualized, 0)} /><Kpi label="Rebalances" value={d.rebalances.length} /></div>
              <div className="pf-grid2">
                <Card title="Positions and target weights"><div className="pf-scroll"><table className="pf-table"><thead><tr><th>Symbol</th><th>Target</th><th>Quantity</th><th>Last</th><th>Value</th><th>Unrealised P&L</th></tr></thead>
                  <tbody>{d.positions.map((p) => <tr key={p.symbol}><td><b>{p.symbol}</b></td><td>{pct(p.target_weight, 1)}</td><td>{num(p.quantity, 2)}</td><td>{num(p.last_price)}</td><td>{money(p.market_value, 'USD')}</td><td className={tone(p.unrealised_pnl)}>{money(p.unrealised_pnl, 'USD')}</td></tr>)}</tbody></table></div></Card>
                {d.series && <Card title="Account value"><LineChart dates={d.series.dates} format={(x) => money(x, 'USD')} baseline={d.capital} area series={[{ name: 'Paper account', values: d.series.equity }]} /></Card>}
              </div>
              <Card title="Rebalance log / signals"><div className="pf-scroll" style={{ maxHeight: 260 }}><table className="pf-table"><thead><tr><th>Decision (signal)</th><th>Executed</th><th>Holdings</th><th>Turnover</th><th>Cost</th></tr></thead><tbody>{d.rebalances.slice().reverse().map((x) => <tr key={x.execution_date}><td>{fdate(x.decision_date)}</td><td>{fdate(x.execution_date)}</td><td>{x.holdings}</td><td>{pct(x.turnover, 0)}</td><td>{money(x.cost, 'USD')}</td></tr>)}</tbody></table></div></Card>
            </>
          )}
          <p className="pf-note">{d.disclaimer}</p>
        </>
      )}
    </>
  )
}

function AnalystTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const [msgs, setMsgs] = useState<{ q: string; a: AnalystReply }[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const examples = ['Why did this strategy fail in 2022?', 'Why is out-of-sample performance weaker?', 'Which parameters are fragile?', 'Does transaction cost matter?', 'Where does this strategy historically struggle?', 'Compare Strategy A and B.', 'Why is drawdown high?']
  const send = async (q: string) => {
    if (!q.trim() || busy) return
    setBusy(true); setText('')
    try { setMsgs((m) => [...m, { q, a: null as never }]); const a = await askAnalyst(s.id, q, v.version); setMsgs((m) => [...m.slice(0, -1), { q, a }]) } catch (e) { setMsgs((m) => [...m.slice(0, -1), { q, a: { state: 'ERROR', answer: errorMessage(e), sections: { key_numbers: [], why: [], limitations: [], sources: [] }, examples: [] } }]) } finally { setBusy(false) }
  }
  return (
    <Card title="AI strategy analyst — explains this strategy's computed results only">
      <div className="pf-chips">{examples.map((e) => <button key={e} className="pf-chip" onClick={() => send(e)}>{e}</button>)}</div>
      <div className="pf-chat">{msgs.map((m, i) => (
        <div key={i}><div className="pf-msg user">{m.q}</div>{m.a && (
          <div className="pf-msg ai"><div className="pf-dim" style={{ fontSize: 10, letterSpacing: '.12em', marginBottom: 4 }}>ANSWER{m.a.state !== 'COMPLETED' && <span className="pf-state">{m.a.state}</span>}</div>
            {m.a.ai?.state === 'COMPLETED' && m.a.ai.text ? <>{m.a.ai.text}<div className="pf-dim" style={{ fontSize: 11, marginTop: 4 }}>Computed answer: {m.a.answer}</div></> : m.a.answer}
            <div className="pf-struct">
              {m.a.sections.key_numbers.length > 0 && <><h4>Key numbers</h4>{m.a.sections.key_numbers.map((k, j) => <div key={j} className="kv"><span>{k.label}</span><b>{k.value}</b></div>)}</>}
              {m.a.sections.why.length > 0 && <><h4>Why</h4><ul>{m.a.sections.why.map((x, j) => <li key={j}>{x}</li>)}</ul></>}
              {m.a.sections.limitations.length > 0 && <><h4>Risks / limitations</h4><ul>{m.a.sections.limitations.map((x, j) => <li key={j}>{x}</li>)}</ul></>}
              {m.a.sections.sources.length > 0 && <><h4>Source metrics</h4><div className="pf-dim">{m.a.sections.sources.join(' · ')}</div></>}
            </div></div>)}</div>))}{busy && <div className="pf-msg ai pf-dim">Working…</div>}</div>
      <div className="pf-row"><input className="pf-input" style={{ flex: 1 }} value={text} placeholder="Ask about this strategy…" onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && send(text)} /><button className="pf-btn primary" disabled={busy || !text.trim()} onClick={() => send(text)}>Send</button></div>
      <p className="pf-note">Answers use stored backtest, walk-forward, robustness, Monte Carlo and regime results for this version. Nothing here is a forecast or a recommendation to trade.</p>
    </Card>
  )
}

function RulesTab({ s, v, onSaved }: { s: StrategyView; v: StrategyView['versions'][number]; onSaved: () => void }) {
  const [spec, setSpec] = useState<Spec>(v.spec)
  const [note, setNote] = useState('')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => setSpec(v.spec), [v])
  const save = async () => { setErr(null); try { await newVersion(s.id, spec, note || undefined); onSaved() } catch (e) { setErr(errorMessage(e)) } }
  return (
    <>
      <Card title={`Version ${v.version} — rules (${s.versions.length} version${s.versions.length > 1 ? 's' : ''}, never overwritten)`}>
        <table className="pf-table"><tbody>{v.rules.map((r, i) => <tr key={i}><td><b>{r.rule}</b></td><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{r.text}</td></tr>)}</tbody></table>
        {s.thesis && <p className="pf-note"><b>Thesis:</b> {s.thesis}</p>}
      </Card>
      <Card title="Change parameters → saves a NEW version">
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ maxWidth: 120 }}><label>Top N</label><input className="pf-input" value={spec.top_n ?? ''} onChange={(e) => setSpec({ ...spec, top_n: e.target.value ? Number(e.target.value) : null })} /></div>
          <div className="pf-field" style={{ maxWidth: 160 }}><label>Rebalance</label><select className="pf-select" value={spec.rebalance} onChange={(e) => setSpec({ ...spec, rebalance: e.target.value })}>{['daily', 'weekly', 'monthly', 'quarterly'].map((x) => <option key={x}>{x}</option>)}</select></div>
          {(['commission_bps', 'spread_bps', 'slippage_bps', 'exchange_fee_bps', 'tax_bps'] as const).map((k) => <div key={k} className="pf-field" style={{ maxWidth: 110 }}><label>{k.replace('_bps', '').replace('_', ' ')} bps</label><input className="pf-input" value={spec.costs[k]} onChange={(e) => setSpec({ ...spec, costs: { ...spec.costs, [k]: Number(e.target.value.replace(/[^0-9.]/g, '')) } })} /></div>)}
        </div>
        {Object.keys(spec.parameters).length > 0 && (
          <div className="pf-row" style={{ marginTop: 8, alignItems: 'flex-end' }}>{Object.entries(spec.parameters).map(([k, val]) => (
            <div key={k} className="pf-field" style={{ maxWidth: 220 }}><label>{k} (value · grid)</label>
              <div className="pf-row" style={{ gap: 4, flexWrap: 'nowrap' }}><input className="pf-input" style={{ width: 70 }} value={val} onChange={(e) => setSpec({ ...spec, parameters: { ...spec.parameters, [k]: Number(e.target.value.replace(/[^0-9.]/g, '')) } })} />
                <input className="pf-input" placeholder="10, 20, 40" value={(spec.param_grid[k] ?? []).join(', ')} onChange={(e) => setSpec({ ...spec, param_grid: { ...spec.param_grid, [k]: e.target.value.split(/[ ,]+/).map(Number).filter((n) => !Number.isNaN(n) && n > 0) } })} /></div></div>))}</div>)}
        <div className="pf-row" style={{ marginTop: 10 }}><input className="pf-input" style={{ maxWidth: 360 }} placeholder="Note for the new version" value={note} onChange={(e) => setNote(e.target.value)} /><button className="pf-btn primary" onClick={save}>Save as version {s.latest_version + 1}</button></div>
        {err && <ErrorBox message={err} />}
      </Card>
    </>
  )
}

export function AlgoStrategyPage() {
  const { id } = useParams()
  const sid = Number(id)
  const strat = useAsync(() => getStrategy(sid), [sid])
  const [tab, setTab] = useState<Tab>('Backtest')
  const [vn, setVn] = useState<number | null>(null)
  if (strat.loading) return <Loading what="Loading strategy" />
  if (strat.error || !strat.data) return <ErrorBox message={strat.error ?? 'Unavailable'} retry={strat.reload} />
  const s = strat.data
  const v = s.versions.find((x) => x.version === (vn ?? s.latest_version)) ?? s.versions[s.versions.length - 1]
  return (
    <>
      <div className="pf-row" style={{ justifyContent: 'space-between' }}>
        <div><h1 className="pf-h1">{s.name}</h1><p className="pf-sub" style={{ margin: 0 }}>{s.thesis.slice(0, 160)}</p></div>
        <div className="pf-row"><select className="pf-select" style={{ width: 150 }} value={v.version} onChange={(e) => setVn(Number(e.target.value))}>{s.versions.map((x) => <option key={x.id} value={x.version}>Version {x.version}{x.note ? ` — ${x.note.slice(0, 24)}` : ''}</option>)}</select><Link className="pf-btn" to="/portfolio/algo">← Strategies</Link></div>
      </div>
      <ValidationPanel v={v.validation} go={(a) => setTab(ACTION_TAB[a] ?? 'Backtest')} />
      <div className="pf-tabs">{TABS.map((t) => <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>{t}</button>)}</div>
      <div key={`${v.id}-${tab}`}>
        {tab === 'Rules' && <RulesTab s={s} v={v} onSaved={() => { setVn(null); strat.reload() }} />}
        {tab === 'Backtest' && <BacktestTab s={s} v={v} />}
        {tab === 'Walk-forward' && <WalkForwardTab s={s} v={v} />}
        {tab === 'Robustness' && <RobustnessTab s={s} v={v} />}
        {tab === 'Optimization' && <OptimizationTab s={s} v={v} />}
        {tab === 'Monte Carlo' && <MonteCarloTab s={s} v={v} />}
        {tab === 'Regimes' && <RegimesTab s={s} v={v} />}
        {tab === 'On my portfolio' && <OnPortfolioTab s={s} v={v} />}
        {tab === 'Paper trading' && <PaperTab s={s} v={v} />}
        {tab === 'Analyst' && <AnalystTab s={s} v={v} />}
        {tab === 'Report' && (
          <Card title="Strategy report"><p style={{ marginTop: 0 }}>A professional PDF with the thesis, rules, methodology, performance, risk, costs, walk-forward, robustness, Monte Carlo, regimes, rebalance history and limitations — built from this version’s stored results.</p>
            <a className="pf-btn primary" href={strategyReportUrl(s.id, v.version)}>DOWNLOAD STRATEGY REPORT (v{v.version})</a>
            <p className="pf-note">Sections without a completed run say so explicitly. Run the backtest, walk-forward, robustness, Monte Carlo and regime tabs first for a complete report.</p></Card>
        )}
      </div>
    </>
  )
}
