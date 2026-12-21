import { useEffect, useState } from 'react'
import { Card } from '../ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../ui/StateViews'
import { listDealScenarios } from '../../lib/api/deals'
import { listStressRuns, runStress, stressApply, stressWhatIf } from '../../lib/api/dealIntelligence'
import { formatCurrencyCompact } from '../../lib/financialFormat'
import type { DcfAssumptionsInput, FragilityRow, StressRun, TwoWayGrid, WhatIfResult } from '../../types/dealIntelligence'
import { AIStateNotice, label, pct, Stat } from './shared'

interface ScenarioOption { id: number; name: string }

const DEFAULT_DCF: DcfAssumptionsInput = {
  projection_years: 5, revenue_growth: '0.05', operating_margin: '0.15', tax_rate: '0.25', da_percent_of_revenue: '0.03',
  capex_percent_of_revenue: '0.04', wc_change_percent_of_revenue: '0.01', terminal_growth: '0.02', wacc: '0.09',
}

const CLASS_CSS: Record<string, string> = {
  'HIGH SENSITIVITY': 'high', 'MEDIUM SENSITIVITY': 'medium', 'LOW SENSITIVITY': 'low', UNAVAILABLE: 'unavailable',
}

function fmtValue(variable: string, value: string): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return value
  if (variable === 'offer_price_per_share') return `$${n.toFixed(2)}`
  if (variable === 'financing_amount' || variable === 'synergy_amount') return formatCurrencyCompact(value)
  return `${(n * 100).toFixed(1)}%`
}

function FragilityMap({ rows }: { rows: FragilityRow[] }) {
  const swings = rows.filter((r) => r.swing).map((r) => Number(r.swing))
  const max = Math.max(...swings, 0.0001)
  return (
    <table className="intel-table">
      <thead><tr><th>Assumption</th><th>Base</th><th>Tested range</th><th>EPS accretion range</th><th>Swing (calculated)</th><th>Classification</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.variable}>
            <td>{r.label}</td>
            <td>{fmtValue(r.variable, r.base_value)}</td>
            {r.classification === 'UNAVAILABLE' ? (
              <td colSpan={3} className="intel-muted">Not tested — {r.reason}</td>
            ) : (
              <>
                <td>{fmtValue(r.variable, r.tested_range![0])} → {fmtValue(r.variable, r.tested_range![1])}</td>
                <td>{pct(r.outcome_min, 2)} to {pct(r.outcome_max, 2)}</td>
                <td>
                  <div>{r.swing_pp} pp</div>
                  <div className="intel-bar-wrap"><div className={`intel-bar intel-bar-${CLASS_CSS[r.classification]}`} style={{ width: `${(Number(r.swing) / max) * 100}%` }} /></div>
                </td>
              </>
            )}
            <td><span className={`intel-badge intel-class-${CLASS_CSS[r.classification]}`}>{r.classification}</span></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Heatmap({ grid, baseOutcome }: { grid: TwoWayGrid; baseOutcome: string | null | undefined }) {
  const lookup = new Map(grid.cells.map((c) => [`${c[grid.x_variable]}|${c[grid.y_variable]}`, c]))
  return (
    <div style={{ overflowX: 'auto' }}>
      <table className="intel-heat">
        <thead>
          <tr><th>{grid.y_label} ↓ / {grid.x_label} →</th>{grid.x_values.map((x) => <th key={x}>{fmtValue(grid.x_variable, x)}</th>)}</tr>
        </thead>
        <tbody>
          {grid.y_values.map((y) => (
            <tr key={y}>
              <th>{fmtValue(grid.y_variable, y)}</th>
              {grid.x_values.map((x) => {
                const cell = lookup.get(`${x}|${y}`)
                const outcome = cell?.outcome ?? null
                const cls = outcome == null ? '' : Number(outcome) < 0 ? 'intel-heat-neg' : 'intel-heat-pos'
                const isBase = outcome != null && baseOutcome != null && Number(outcome) === Number(baseOutcome)
                return <td key={x} className={`${cls} ${isBase ? 'intel-heat-base' : ''}`} title={cell?.reason ?? undefined}>{outcome == null ? 'n/a' : pct(outcome, 1)}</td>
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="intel-muted intel-small">Cells show EPS accretion/(dilution) from the deterministic deal engine. Outlined cell = base case; red = dilutive.</p>
    </div>
  )
}

export function StressTab({ dealId, onChanged }: { dealId: number; onChanged: () => void }) {
  const [scenarios, setScenarios] = useState<ScenarioOption[] | null>(null)
  const [scenarioId, setScenarioId] = useState<number | null>(null)
  const [run, setRun] = useState<StressRun | null>(null)
  const [running, setRunning] = useState(false)
  const [useAi, setUseAi] = useState(true)
  const [withDcf, setWithDcf] = useState(false)
  const [dcf, setDcf] = useState<DcfAssumptionsInput>(DEFAULT_DCF)
  const [error, setError] = useState<string | null>(null)
  const [whatIf, setWhatIf] = useState<WhatIfResult | null>(null)
  const [applyName, setApplyName] = useState('')
  const [custom, setCustom] = useState<{ variable: string; value: string }>({ variable: 'offer_price_per_share', value: '' })

  useEffect(() => {
    Promise.all([listDealScenarios(dealId), listStressRuns(dealId)])
      .then(([s, runs]) => {
        const options = s.items.map((x: { id: number; name: string }) => ({ id: x.id, name: x.name }))
        setScenarios(options)
        setScenarioId(options[0]?.id ?? null)
        const latest = runs.find((r) => r.state === 'COMPLETED' || r.state === 'PARTIAL') ?? runs[0] ?? null
        setRun(latest)
        if (latest?.scenario_id && options.some((o) => o.id === latest.scenario_id)) setScenarioId(latest.scenario_id)
      })
      .catch(() => setError('Could not load scenarios.'))
  }, [dealId])

  async function handleRun() {
    if (scenarioId == null) return
    setRunning(true)
    setError(null)
    setWhatIf(null)
    try {
      setRun(await runStress(dealId, scenarioId, useAi, withDcf ? dcf : null))
      onChanged()
    } catch {
      setError('Stress run failed.')
    } finally {
      setRunning(false)
    }
  }

  async function testOverride(overrides: Record<string, string>, save: boolean) {
    if (scenarioId == null) return
    setError(null)
    try {
      setWhatIf(save ? await stressApply(dealId, scenarioId, overrides, applyName.trim() || `Stress: ${Object.keys(overrides).map(label).join(', ')}`) : await stressWhatIf(dealId, scenarioId, overrides))
      if (save) onChanged()
    } catch (err) {
      const detail = (err as { detail?: unknown }).detail
      setError(typeof detail === 'string' ? detail : 'That test could not be run.')
    }
  }

  if (!scenarios) return error ? <ErrorState description={error} /> : <LoadingState label="Loading scenarios…" />
  if (scenarios.length === 0) {
    return <EmptyState title="Save a scenario first" description="Stress testing runs around a saved deal scenario (Scenario & Synergies tab). The base case is never modified." />
  }

  const result = run?.result
  const rows = result?.fragility_map ?? []
  const interpretation = run?.interpretation

  return (
    <div>
      <Card title="Deal Stress Agent — fragility map">
        <p className="intel-muted">
          Every number comes from the deterministic deal and DCF engines. The AI only interprets the finished table; it cannot calculate or change the base
          case. Sensitivity classes are by calculated swing in EPS accretion (HIGH ≥ 5 pp, MEDIUM ≥ 1 pp).
        </p>
        <div className="intel-toolbar">
          <label>Scenario
            <select value={scenarioId ?? ''} onChange={(e) => setScenarioId(Number(e.target.value))}>
              {scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <label><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI interpretation</label>
          <label><input type="checkbox" checked={withDcf} onChange={(e) => setWithDcf(e.target.checked)} /> Include DCF check</label>
          <button className="intel-btn intel-btn-primary" onClick={handleRun} disabled={running}>{running ? 'Stress testing…' : 'Run stress test'}</button>
        </div>
        {withDcf && (
          <div className="intel-toolbar">
            {(Object.keys(DEFAULT_DCF) as (keyof DcfAssumptionsInput)[]).map((key) => (
              <label key={key}>{label(key)}
                <input type="text" size={6} value={String(dcf[key])} onChange={(e) => setDcf({ ...dcf, [key]: key === 'projection_years' ? Number(e.target.value) || 5 : e.target.value })} />
              </label>
            ))}
          </div>
        )}
        {error && <ErrorState description={error} />}
      </Card>

      {running && <LoadingState label="Running scenarios through the deal engine…" />}
      {!running && !run && <EmptyState title="No stress test yet" description="Run a stress test to see which assumptions the deal outcome actually depends on." />}

      {!running && run && (
        <>
          <AIStateNotice state={run.state} error={run.error} message={run.state === 'NO_EVIDENCE' || run.state === 'VALIDATION_ERROR' ? run.error : undefined} />
          {result?.base?.outcome != null && (
            <>
              <div className="intel-stats">
                <Stat label="Base EPS accretion/(dilution)" value={pct(result.base.outcome, 2)} tone={Number(result.base.outcome) < 0 ? 'danger' : 'good'} />
                <Stat label="Transaction value" value={formatCurrencyCompact(result.base.transaction_value)} />
                <Stat label="Engine runs" value={`${result.engine_runs}/${result.run_budget}`} />
                <Stat label="High-sensitivity drivers" value={rows.filter((r) => r.classification === 'HIGH SENSITIVITY').length} />
              </div>

              {interpretation && (
                <div className="intel-ai-box">
                  <span className="intel-ai-label">{interpretation.source === 'ai' ? 'AI interpretation (numbers below are calculated)' : 'Summary of calculated results'}</span>
                  <p>{interpretation.explanation}</p>
                  {interpretation.rejected_ai_explanation && <p className="intel-muted">{interpretation.rejected_ai_explanation}</p>}
                  {(interpretation.suggested_tests ?? []).length > 0 && (
                    <>
                      <div className="intel-list-title">Suggested tests (they do not change the base case)</div>
                      {(interpretation.suggested_tests ?? []).map((t, i) => (
                        <div key={i} className="intel-toolbar">
                          <span><strong>{t.label}</strong>: {fmtValue(t.variable, t.low)} – {fmtValue(t.variable, t.high)} <span className="intel-muted">{t.rationale}</span></span>
                          <button className="intel-btn" onClick={() => testOverride({ [t.variable]: t.low }, false)}>Run Scenario (low)</button>
                          <button className="intel-btn" onClick={() => testOverride({ [t.variable]: t.high }, false)}>Run Scenario (high)</button>
                        </div>
                      ))}
                    </>
                  )}
                </div>
              )}

              <Card title="Deal fragility map"><FragilityMap rows={rows} /></Card>

              {(result.breakpoints ?? []).length > 0 && (
                <Card title="Breakpoints (EPS accretion = 0)">
                  <div className="intel-grid-2">
                    {(result.breakpoints ?? []).map((b) => (
                      <div key={b.variable} className="intel-breakpoint">
                        <div className="intel-muted">{b.label}</div>
                        {b.found ? (
                          <>
                            <div className="intel-big">{fmtValue(b.variable, b.value!)}</div>
                            <div className="intel-small">EPS accretion crosses zero here (base {fmtValue(b.variable, b.base_value)}).</div>
                            <div className="intel-actions">
                              <button className="intel-btn" onClick={() => testOverride({ [b.variable]: b.value! }, false)}>Run Scenario</button>
                            </div>
                          </>
                        ) : <div className="intel-small intel-muted">No breakpoint within {fmtValue(b.variable, b.search_range[0])} – {fmtValue(b.variable, b.search_range[1])}: {b.reason}</div>}
                      </div>
                    ))}
                  </div>
                </Card>
              )}

              {result.two_way && <Card title={`Two-way sensitivity: ${result.two_way.x_label} × ${result.two_way.y_label}`}><Heatmap grid={result.two_way} baseOutcome={result.base.outcome} /></Card>}

              {result.dcf && (
                <Card title="DCF check against the price paid">
                  {result.dcf.valid ? (
                    <>
                      <div className="intel-stats">
                        <Stat label="DCF equity value" value={formatCurrencyCompact(result.dcf.dcf_equity_value)} />
                        <Stat label="Equity purchase price" value={formatCurrencyCompact(result.dcf.equity_purchase_price)} />
                        <Stat label="DCF supports price" value={result.dcf.supports_price ? 'Yes' : 'No'} tone={result.dcf.supports_price ? 'good' : 'danger'} />
                      </div>
                      {(result.dcf.breakpoints ?? []).map((b) => (
                        <p key={b.field} className="intel-small"><strong>{label(b.field)}:</strong> {b.found ? `${pct(b.value, 2)} — ${b.meaning}` : b.reason}</p>
                      ))}
                    </>
                  ) : <p className="intel-muted">{result.dcf.reason}</p>}
                </Card>
              )}

              <Card title="Run your own test">
                <div className="intel-toolbar">
                  <select value={custom.variable} onChange={(e) => setCustom({ ...custom, variable: e.target.value })} aria-label="Variable">
                    {rows.filter((r) => r.classification !== 'UNAVAILABLE').map((r) => <option key={r.variable} value={r.variable}>{r.label}</option>)}
                  </select>
                  <input type="text" placeholder="value (e.g. 0.12 or 45)" value={custom.value} onChange={(e) => setCustom({ ...custom, value: e.target.value })} aria-label="Value" />
                  <button className="intel-btn" disabled={!custom.value} onClick={() => testOverride({ [custom.variable]: custom.value }, false)}>Run Scenario</button>
                  <input type="text" placeholder="Name for new scenario" value={applyName} onChange={(e) => setApplyName(e.target.value)} aria-label="New scenario name" />
                  <button className="intel-btn" disabled={!custom.value} onClick={() => testOverride({ [custom.variable]: custom.value }, true)}>Apply as Scenario</button>
                </div>
                {whatIf && (
                  <div className="intel-exposure">
                    {whatIf.outcome != null ? (
                      <>EPS accretion/(dilution): <strong>{pct(whatIf.outcome, 2)}</strong> (base {pct(whatIf.base_outcome, 2)}, change {whatIf.delta_percentage_points} pp).</>
                    ) : <>Not computable: {whatIf.reason}</>}
                    {whatIf.saved && <> Saved as a <strong>new</strong> scenario; the base case was not changed.</>}
                  </div>
                )}
              </Card>
            </>
          )}
        </>
      )}
    </div>
  )
}
