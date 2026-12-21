import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { comparePortfolios, errorMessage, listPortfolios, type Compare, type ListRow } from '../lib/api/portfolio'
import { HBars, Heatmap, LineChart, Scatter } from './charts'
import { fdate, money, num, pct, PALETTE } from './format'
import { Card, ErrorBox, Loading } from './ui'

function cellText(f: string, v: number | string | null, ccy: string) {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'string') return v
  return f === 'money' ? money(v, ccy, true) : f === 'pct' ? pct(v, 1) : num(v)
}

export function ComparePage() {
  const [params] = useSearchParams()
  const [rows, setRows] = useState<ListRow[]>([])
  const [picked, setPicked] = useState<number[]>(() => (params.get('ids') ?? '').split(',').map(Number).filter(Boolean))
  const [sameStart, setSameStart] = useState('')
  const [align, setAlign] = useState(true)
  const [data, setData] = useState<Compare | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { listPortfolios().then((r) => setRows(r.portfolios.filter((p) => p.status === 'ok'))).catch((e) => setError(errorMessage(e))) }, [])
  const toggle = (id: number) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length < 6 ? [...p, id] : p))
  const run = async () => {
    setBusy(true); setError(null)
    const common = picked.map((id) => rows.find((r) => r.id === id)?.start_date ?? '').filter(Boolean).sort().pop()
    try { setData(await comparePortfolios(picked, sameStart || (align ? common : undefined))) } catch (e) { setError(errorMessage(e)); setData(null) } finally { setBusy(false) }
  }
  const name = (id: number | string) => data?.portfolios.find((p) => p.id === Number(id))?.name ?? String(id)
  const ccy = data?.portfolios[0]?.base_currency ?? 'USD'

  return (
    <>
      <h1 className="pf-h1">Compare portfolios</h1>
      <p className="pf-sub">Pick 2–6 portfolios. Use a common start date to compare them as if all were created on the same day with their original weights.</p>
      {error && <ErrorBox message={error} />}
      <Card title="Select">
        {rows.length < 2 ? <div className="pf-dim">You need at least two saved portfolios with available data.</div> : (
          <div className="pf-row">{rows.map((r) => <button key={r.id} className={`pf-btn ${picked.includes(r.id) ? 'on' : ''}`} onClick={() => toggle(r.id)}>{picked.includes(r.id) ? '✓ ' : ''}{r.name}</button>)}</div>
        )}
        <div className="pf-row" style={{ marginTop: 12, alignItems: 'flex-end' }}>
          <div className="pf-field" style={{ maxWidth: 220 }}><label>Common start date (optional override)</label><input className="pf-input" type="date" value={sameStart} onChange={(e) => setSameStart(e.target.value)} /></div>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', paddingBottom: 8 }}><input type="checkbox" checked={align} onChange={(e) => setAlign(e.target.checked)} />Align all portfolios to the latest start date (like-for-like period)</label>
          <button className="pf-btn primary" disabled={picked.length < 2 || busy} onClick={run}>{busy ? 'Comparing…' : 'Compare'}</button>
        </div>
      </Card>
      {busy && <Loading what="Rebuilding portfolios" />}
      {data && !busy && (
        <>
          {data.same_start_date && <div className="pf-banner" style={{ marginTop: 14 }}>All portfolios are rebuilt from {fdate(data.same_start_date)} with their original weights, so every metric covers the same historical period.</div>}
          {data.notes.map((n, i) => <div key={i} className="pf-banner" style={{ marginTop: 14 }}>{n}</div>)}
          <Card title="Side-by-side metrics">
            <div className="pf-scroll"><table className="pf-table">
              <thead><tr><th />{data.portfolios.map((p) => <th key={p.id}>{p.name}{p.mode === 'mock' ? ' (MOCK)' : ''}<div className="pf-dim" style={{ fontWeight: 400, letterSpacing: 0 }}>from {fdate(p.start_date)}</div></th>)}</tr></thead>
              <tbody>{data.table.map((r) => (
                <tr key={r.key}><td>{r.label}</td>{r.values.map((v, i) => <td key={i} className={r.leader_index === i ? 'pf-pos' : ''}>{cellText(r.format, v, data.portfolios[i].base_currency)}{r.leader_index === i ? ' ▲' : ''}</td>)}</tr>
              ))}</tbody>
            </table></div>
            <p className="pf-note">▲ marks the more favourable value on measurable rows (higher return/Sharpe/diversification, lower volatility/concentration/beta). It describes the numbers, not what to buy.</p>
          </Card>
          <div className="pf-grid2" style={{ marginTop: 14 }}>
            <Card title={`Cumulative performance, rebased to 100 (${fdate(data.common_window.start)} → ${fdate(data.common_window.end)})`}>
              <LineChart dates={data.growth_of_100.dates} format={(v) => v.toFixed(0)} baseline={100}
                series={[...Object.entries(data.growth_of_100.series).map(([id, v], i) => ({ name: name(id), values: v, color: PALETTE[i % PALETTE.length] })),
                  ...(data.growth_of_100.benchmark ? [{ name: data.growth_of_100.benchmark.label, values: data.growth_of_100.benchmark.values, color: '#6b7a90', dashed: true }] : [])]} />
            </Card>
            <Card title="Risk and benchmark-relative comparison">
              {['volatility', 'max_drawdown', 'excess_return'].map((key) => {
                const row = data.table.find((r) => r.key === key)
                if (!row) return null
                return (
                  <div key={key} style={{ marginBottom: 12 }}>
                    <div className="pf-dim" style={{ marginBottom: 4 }}>{key === 'excess_return' ? 'Excess price return vs each portfolio’s benchmark' : row.label}</div>
                    <HBars rows={data.portfolios.map((p, i) => ({ name: p.name, value: typeof row.values[i] === 'number' ? (row.values[i] as number) : 0, color: PALETTE[i % PALETTE.length] }))} format={(v) => pct(v, 1, key === 'excess_return')} />
                  </div>
                )
              })}
            </Card>
            <Card title="Drawdown">
              <LineChart dates={data.drawdown.dates} format={(v) => pct(v, 0)} series={Object.entries(data.drawdown.series).map(([id, v], i) => ({ name: name(id), values: v, color: PALETTE[i % PALETTE.length] }))} />
            </Card>
            <Card title="Rolling 63-day volatility">
              {Object.entries(data.rolling_volatility).map(([id, r], i) => <div key={id} style={{ marginBottom: 6 }}><div className="pf-dim">{name(id)}</div>
                <LineChart dates={r.dates} height={110} format={(v) => pct(v, 0)} series={[{ name: name(id), values: r.values, color: PALETTE[i % PALETTE.length] }]} /></div>)}
            </Card>
            <Card title="Risk vs return">
              <Scatter xLabel="Volatility (annualized)" yLabel={data.risk_return[0]?.return_basis === 'annualized' ? 'Annualized return' : 'Total return'}
                points={data.risk_return.filter((p) => p.volatility !== null && p.return !== null).map((p) => ({ name: p.name, x: p.volatility as number, y: p.return as number }))} />
            </Card>
            <Card title="Portfolio-to-portfolio correlation (daily returns)">
              {data.portfolio_correlation ? <Heatmap names={data.portfolio_correlation.names} matrix={data.portfolio_correlation.matrix} /> : <div className="pf-gap"><b>Unavailable</b> — fewer than 30 overlapping trading days.</div>}
            </Card>
            {Object.entries(data.allocations).map(([id, al]) => (
              <Card key={`al${id}`} title={`Allocation — ${name(id)}`}><HBars rows={al.map((x) => ({ name: x.symbol, value: x.weight }))} format={(v) => pct(v, 0)} /></Card>
            ))}
            {Object.entries(data.sector_exposure).map(([id, sx]) => (
              <Card key={`sx${id}`} title={`Sector — ${name(id)}`}><HBars rows={sx.map((x) => ({ name: x.name, value: x.weight }))} format={(v) => pct(v, 0)} /></Card>
            ))}
            {Object.entries(data.contributions).map(([id, cx]) => (
              <Card key={`cx${id}`} title={`Contribution to return — ${name(id)}`}><HBars rows={cx.filter((x) => x.contribution !== null).map((x) => ({ name: x.symbol, value: x.contribution as number }))} format={(v) => pct(v, 1, true)} /></Card>
            ))}
          </div>
          {data.portfolios.some((p) => p.base_currency !== ccy) && <p className="pf-note">Mixed base currencies: compare percentages, not absolute values.</p>}
        </>
      )}
    </>
  )
}
