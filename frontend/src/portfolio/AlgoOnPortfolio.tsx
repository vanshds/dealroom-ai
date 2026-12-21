import { useState } from 'react'
import { errorMessage, listPortfolios } from '../lib/api/portfolio'
import { getRun, startRun, type PortfolioTest, type Run, type StrategyView } from '../lib/api/portfolioAlgo'
import { LineChart } from './charts'
import { num, pct, PALETTE } from './format'
import { LearnStrip } from './AlgoLearn'
import { Card, ErrorBox, Loading, useAsync } from './ui'

const ACTION_TEXT: Record<string, string> = { hold: 'Keep', increase: 'Rule holds more', reduce: 'Rule holds less', exit: 'Rule would sell', add: 'Rule would add' }

export function OnPortfolioTab({ s, v }: { s: StrategyView; v: StrategyView['versions'][number] }) {
  const pf = useAsync(listPortfolios, [])
  const [pid, setPid] = useState('')
  const [capital, setCapital] = useState('100000')
  const [start, setStart] = useState('')
  const [run, setRun] = useState<Run | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true); setErr(null); setRun(null)
    try {
      let r = await startRun(s.id, 'portfolio_test', { portfolio_id: Number(pid), capital: Number(capital) || 100000, start: start || undefined }, v.version)
      setRun(r)
      for (let i = 0; i < 150 && (r.status === 'queued' || r.status === 'running'); i++) { await new Promise((x) => setTimeout(x, 1800)); r = await getRun(r.id); setRun(r) }
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const res = run?.status === 'completed' ? (run.result as unknown as PortfolioTest) : null
  return (
    <>
      <Card title="Run this rule on one of my portfolios">
        <p className="pf-note" style={{ marginTop: 0 }}>The rule is limited to the portfolio's own holdings and compared with simply holding that portfolio unchanged. Both start with the same money. This is a study of the past, not an instruction to trade.</p>
        {!v.validation.validated && <div className="pf-banner"><b>This version is not validated yet.</b> A good-looking result here can be luck or overfitting. Run the validation steps above before reading anything into it.</div>}
        <div className="pf-row" style={{ alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ minWidth: 220 }}><label>Portfolio</label>
            <select className="pf-select" value={pid} onChange={(e) => setPid(e.target.value)}><option value="">Choose…</option>{(pf.data?.portfolios ?? []).map((p) => <option key={p.id} value={p.id} disabled={p.holdings < 2}>{p.name} ({p.holdings} holdings)</option>)}</select></div>
          <div className="pf-field"><label>Start date (blank = 5 years ago)</label><input className="pf-input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></div>
          <div className="pf-field" style={{ maxWidth: 150 }}><label>Starting capital</label><input className="pf-input" inputMode="decimal" value={capital} onChange={(e) => setCapital(e.target.value.replace(/[^0-9.]/g, ''))} /></div>
          <button className="pf-btn primary" disabled={!pid || busy} onClick={go}>{busy ? 'Running…' : 'Compare rule with holding'}</button>
        </div>
      </Card>
      {err && <ErrorBox message={err} />}
      {run && run.status === 'failed' && <ErrorBox message={`Run failed: ${run.error}`} />}
      {run && (run.status === 'queued' || run.status === 'running') && <Loading what="Comparing — the first run downloads and caches prices for the holdings" />}
      {res && run && (
        <>
          <LearnStrip runId={run.id} kind="portfolio_test" />
          <Card title={`${res.portfolio.name}: rule versus holding unchanged (${res.window[0]} → ${res.window[1]})`}>
            <LineChart dates={res.series.dates} format={(x) => x.toFixed(0)} baseline={100}
              series={[{ name: 'Rule (net of costs)', values: res.series.rule, color: PALETTE[0] }, { name: 'Portfolio held unchanged', values: res.series.hold, color: PALETTE[1] }, ...(res.series.benchmark ? [{ name: 'Benchmark', values: res.series.benchmark, color: PALETTE[2] }] : [])]} />
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Series</th><th>Total return</th><th>CAGR</th><th>Volatility</th><th>Sharpe</th><th>Max drawdown</th></tr></thead>
              <tbody>{res.table.map((r) => <tr key={r.label}><td><b>{r.label}</b></td><td>{pct(r.total_return, 1, true)}</td><td>{pct(r.cagr, 1, true)}</td><td>{pct(r.volatility, 1)}</td><td>{num(r.sharpe)}</td><td>{pct(r.max_drawdown, 1)}</td></tr>)}</tbody></table></div>
            <p className="pf-note">Rebased to 100. The rule pays its trading costs at every rebalance; the held portfolio pays the same per-side cost once on entry.</p>
          </Card>
          <Card title={`What the rule says today (closing prices of ${res.today.as_of})`}>
            <div className="pf-scroll"><table className="pf-table"><thead><tr><th>Holding</th><th>Portfolio now</th><th>Rule would hold</th><th>Difference</th></tr></thead>
              <tbody>{res.today.rows.map((r) => <tr key={r.symbol}><td><b>{r.symbol}</b></td><td>{pct(r.current_weight, 1)}</td><td>{pct(r.rule_weight, 1)}</td><td>{ACTION_TEXT[r.action]}</td></tr>)}
                {res.today.rule_cash > 0.005 && <tr><td><b>Cash</b></td><td>—</td><td>{pct(res.today.rule_cash, 1)}</td><td>Rule holds cash</td></tr>}</tbody></table></div>
            <p className="pf-note">{res.today.disclaimer}</p>
          </Card>
          {res.notes.map((n, i) => <div key={i} className="pf-gap">{n}</div>)}
          {res.survivorship_bias && <div className="pf-banner">Survivorship caveat: the holdings are securities you chose today, which flatters any backtest.</div>}
        </>
      )}
    </>
  )
}
