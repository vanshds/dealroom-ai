import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { Tabs } from '../components/ui/Tabs'
import { ErrorState, LoadingState, Unavailable } from '../components/ui/StateViews'
import { ApiError, getComparableCompanies, getMarketSnapshot, runDcf, runValuationWorkbench } from '../lib/api'
import { formatCurrencyCompact as money, formatMultiple, formatShares } from '../lib/financialFormat'
import { LineTrendChart } from '../components/ui/charts/LineTrendChart'
import { SensitivityHeatmap } from '../components/ui/charts/SensitivityHeatmap'
import type { MarketSnapshot } from '../lib/api/marketData'
import type { ComparableCompaniesResult, DCFAssumptions, DCFResult, ValuationSummary } from '../types/valuation'
import './CompanyValuationPage.css'

const DEFAULT_ASSUMPTIONS = {
  projection_years: '5',
  revenue_growth: '8',
  operating_margin: '20',
  tax_rate: '25',
  da_percent_of_revenue: '4',
  capex_percent_of_revenue: '4',
  wc_change_percent_of_revenue: '0',
  terminal_growth: '2.5',
  wacc: '10',
}

function toAssumptions(form: typeof DEFAULT_ASSUMPTIONS): DCFAssumptions {
  return {
    projection_years: Number(form.projection_years),
    revenue_growth: String(Number(form.revenue_growth) / 100),
    operating_margin: String(Number(form.operating_margin) / 100),
    tax_rate: String(Number(form.tax_rate) / 100),
    da_percent_of_revenue: String(Number(form.da_percent_of_revenue) / 100),
    capex_percent_of_revenue: String(Number(form.capex_percent_of_revenue) / 100),
    wc_change_percent_of_revenue: String(Number(form.wc_change_percent_of_revenue) / 100),
    terminal_growth: String(Number(form.terminal_growth) / 100),
    wacc: String(Number(form.wacc) / 100),
  }
}

function DcfTab({ companyId }: { companyId: number }) {
  const [form, setForm] = useState(DEFAULT_ASSUMPTIONS)
  const [result, setResult] = useState<DCFResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  function update(patch: Partial<typeof form>) {
    setForm((prev) => ({ ...prev, ...patch }))
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const r = await runDcf(companyId, toAssumptions(form))
      setResult(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to run DCF.')
    } finally {
      setLoading(false)
    }
  }

  const fields: Array<[keyof typeof form, string, string]> = [
    ['projection_years', 'Forecast years', ''],
    ['revenue_growth', 'Revenue growth', '%'],
    ['operating_margin', 'Operating (EBIT) margin', '%'],
    ['tax_rate', 'Tax rate', '%'],
    ['da_percent_of_revenue', 'D&A % of revenue', '%'],
    ['capex_percent_of_revenue', 'CapEx % of revenue', '%'],
    ['wc_change_percent_of_revenue', 'Change in NWC % of revenue', '%'],
    ['wacc', 'WACC', '%'],
    ['terminal_growth', 'Terminal growth', '%'],
  ]

  return (
    <div>
      <form className="dcf-form" onSubmit={handleSubmit}>
        <div className="dcf-form-grid">
          {fields.map(([key, label]) => (
            <label key={key}>
              {label}
              <input type="number" value={form[key]} onChange={(e) => update({ [key]: e.target.value } as Partial<typeof form>)} />
            </label>
          ))}
        </div>
        <button type="submit" className="primary-button" disabled={loading}>
          {loading ? 'Running…' : 'Run DCF'}
        </button>
        {error && <p className="error-message">{error}</p>}
      </form>

      {result && (
        <Card title="Result">
          {!result.valid ? (
            <ErrorState title="DCF could not be computed" description={result.error ?? undefined} />
          ) : (
            <>
              <dl className="dcf-summary">
                <div><dt>Base revenue</dt><dd>{money(result.base_revenue)}</dd></div>
                <div><dt>Sum of PV of FCF</dt><dd>{money(result.sum_of_present_value_of_fcf)}</dd></div>
                <div><dt>Terminal value</dt><dd>{money(result.terminal_value)}</dd></div>
                <div><dt>PV of terminal value</dt><dd>{money(result.present_value_of_terminal_value)}</dd></div>
                <div><dt>Enterprise value</dt><dd>{money(result.enterprise_value)}</dd></div>
                <div>
                  <dt>Equity value</dt>
                  <dd>{result.equity_value.value === null ? <Unavailable reason={result.equity_value.reason} /> : money(result.equity_value.value)}</dd>
                </div>
              </dl>

              <table className="projection-table">
                <thead>
                  <tr>
                    <th>Year</th><th>Revenue</th><th>EBIT</th><th>NOPAT</th><th>Unlevered FCF</th><th>PV</th>
                  </tr>
                </thead>
                <tbody>
                  {result.projections.map((p) => (
                    <tr key={p.year}>
                      <td>{p.year}</td><td>{money(p.revenue)}</td><td>{money(p.ebit)}</td>
                      <td>{money(p.nopat)}</td><td>{money(p.unlevered_free_cash_flow)}</td><td>{money(p.present_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </Card>
      )}

      {result?.valid && result.projections.length > 0 && (
        <Card title="Forecast Revenue & FCF">
          <LineTrendChart
            points={[
              ...result.historical_fcf
                .filter((p) => p.free_cash_flow !== null)
                .slice(-6) // most recent 6 years of history - 70+ years of SEC data would crowd the axis unreadably
                .map((p) => ({ label: String(p.period.fiscal_year), value: Number(p.free_cash_flow) })),
              ...result.projections.map((p) => ({ label: `Y${p.year}`, value: Number(p.unlevered_free_cash_flow) })),
            ]}
          />
          <p className="chart-caption">Unlevered FCF — solid history where available, forecast years labeled Y1…Yn.</p>
        </Card>
      )}
    </div>
  )
}

function MarketSnapshotCard({ companyId }: { companyId: number }) {
  const [snapshot, setSnapshot] = useState<MarketSnapshot | null | undefined>(undefined)
  const [error, setError] = useState(false)

  useEffect(() => {
    let cancelled = false
    getMarketSnapshot(companyId)
      .then((s) => !cancelled && setSnapshot(s))
      .catch(() => !cancelled && setError(true))
    return () => {
      cancelled = true
    }
  }, [companyId])

  if (error) return null // market data is optional infrastructure - never block the rest of the valuation page on it
  if (snapshot === undefined) return <LoadingState label="Loading market snapshot…" />

  const fields: [string, string | null, boolean][] = snapshot
    ? [
        ['Share price', snapshot.share_price, true],
        ['Market cap', snapshot.market_cap, true],
        ['Enterprise value', snapshot.enterprise_value, true],
        ['Shares outstanding', snapshot.shares_outstanding, false],
        ['Net debt', snapshot.net_debt, true],
      ]
    : []

  return (
    <Card title="Market Snapshot">
      {snapshot === null ? (
        <Unavailable reason="no market data has been ingested for this company yet" />
      ) : (
        <>
          <div className="dcf-summary">
            {fields.map(([label, value, isMoney]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value === null ? <Unavailable /> : isMoney ? money(value) : formatShares(value)}</dd>
              </div>
            ))}
          </div>
          <p className="market-snapshot-provenance">
            Source: {snapshot.source_provider} · As of {snapshot.as_of_date}
            {snapshot.quality_status && ` · ${snapshot.quality_status}`}
          </p>
        </>
      )}
    </Card>
  )
}

function CompsTab({ companyId }: { companyId: number }) {
  const [result, setResult] = useState<ComparableCompaniesResult | null>(null)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')

  useEffect(() => {
    let cancelled = false
    getComparableCompanies(companyId)
      .then((r) => {
        if (cancelled) return
        setResult(r)
        setState('ready')
      })
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [companyId])

  if (state === 'loading') return <LoadingState label="Loading peers…" />
  if (state === 'error' || !result) return <ErrorState description="Could not load comparable companies." />

  return (
    <div>
      <p>{result.peer_count} peers selected. Full comparable-companies workspace: <Link to={`/companies/${companyId}/comps`}>open dedicated page</Link>.</p>
    </div>
  )
}

function WorkbenchTab({ companyId }: { companyId: number }) {
  const [form, setForm] = useState(DEFAULT_ASSUMPTIONS)
  const [result, setResult] = useState<ValuationSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const baseWacc = Number(form.wacc)
      const baseGrowth = Number(form.terminal_growth)
      // A small grid centered on the entered assumptions - 1pt WACC steps,
      // 0.5pt terminal-growth steps, clamped to sane bounds.
      const waccValues = [-2, -1, 0, 1, 2]
        .map((d) => baseWacc + d)
        .filter((v) => v > 0)
        .map((v) => String(v / 100))
      const growthValues = [-1, -0.5, 0, 0.5, 1]
        .map((d) => baseGrowth + d)
        .filter((v) => v >= 0 && v < baseWacc)
        .map((v) => String(v / 100))

      const r = await runValuationWorkbench(companyId, toAssumptions(form), undefined, waccValues, growthValues)
      setResult(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to build valuation workbench.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div>
      <form onSubmit={handleSubmit} className="dcf-form">
        <p className="workbench-note">Uses the same DCF assumptions as the DCF tab, plus default peer filters, combined into one workbench summary (M3.4) — methods are never averaged together.</p>
        <div className="dcf-form-grid">
          <label>
            Revenue growth %
            <input type="number" value={form.revenue_growth} onChange={(e) => setForm({ ...form, revenue_growth: e.target.value })} />
          </label>
          <label>
            WACC %
            <input type="number" value={form.wacc} onChange={(e) => setForm({ ...form, wacc: e.target.value })} />
          </label>
        </div>
        <button type="submit" className="primary-button" disabled={loading}>{loading ? 'Building…' : 'Build workbench'}</button>
        {error && <p className="error-message">{error}</p>}
      </form>

      {result && (
        <>
          <Card title="Valuation Summary">
            <dl className="dcf-summary">
              <div>
                <dt>DCF Enterprise Value</dt>
                <dd>{result.dcf_enterprise_value === null ? <Unavailable /> : money(result.dcf_enterprise_value)}</dd>
              </div>
              <div>
                <dt>DCF Equity Value</dt>
                <dd>{result.dcf_equity_value.value === null ? <Unavailable reason={result.dcf_equity_value.reason} /> : money(result.dcf_equity_value.value)}</dd>
              </div>
            </dl>
          </Card>

          <Card title="Trading Comps">
            <dl className="dcf-summary">
              <div>
                <dt>P/E</dt>
                <dd>{result.financial_metrics.pe_ratio?.value == null ? <Unavailable reason={result.financial_metrics.pe_ratio?.reason} /> : formatMultiple(result.financial_metrics.pe_ratio.value)}</dd>
              </div>
              <div>
                <dt>EV / Revenue</dt>
                <dd>{result.financial_metrics.ev_to_revenue?.value == null ? <Unavailable reason={result.financial_metrics.ev_to_revenue?.reason} /> : formatMultiple(result.financial_metrics.ev_to_revenue.value)}</dd>
              </div>
              <div>
                <dt>EV / EBITDA</dt>
                <dd>{result.financial_metrics.ev_to_ebitda?.value == null ? <Unavailable reason={result.financial_metrics.ev_to_ebitda?.reason} /> : formatMultiple(result.financial_metrics.ev_to_ebitda.value)}</dd>
              </div>
              <div>
                <dt>P/B</dt>
                <dd>{result.financial_metrics.price_to_book?.value == null ? <Unavailable reason={result.financial_metrics.price_to_book?.reason} /> : formatMultiple(result.financial_metrics.price_to_book.value)}</dd>
              </div>
            </dl>
          </Card>

          {result.dcf.projections.length > 0 && (
            <Card title="DCF Forecast">
              <table className="projection-table">
                <thead>
                  <tr><th>Year</th><th>Revenue</th><th>EBIT</th><th>NOPAT</th><th>Unlevered FCF</th></tr>
                </thead>
                <tbody>
                  {result.dcf.projections.map((p) => (
                    <tr key={p.year}>
                      <td>{p.year}</td><td>{money(p.revenue)}</td><td>{money(p.ebit)}</td>
                      <td>{money(p.nopat)}</td><td>{money(p.unlevered_free_cash_flow)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          {result.dcf_sensitivity && result.dcf_sensitivity.cells.length > 0 && (
            <Card title="DCF Sensitivity — Enterprise Value by WACC × Terminal Growth">
              <SensitivityHeatmap cells={result.dcf_sensitivity.cells} />
            </Card>
          )}

          <Card title="Methodology">
            <ul>
              {result.methodology_notes.map((note, i) => <li key={i}>{note}</li>)}
            </ul>
          </Card>

          {result.unavailable.length > 0 && (
            <Card title="Data Gaps">
              <ul>
                {result.unavailable.map((u, i) => <li key={i}><Unavailable reason={u} /></li>)}
              </ul>
            </Card>
          )}
        </>
      )}
    </div>
  )
}

export function CompanyValuationPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  if (!id) return <ErrorState description="Invalid company." />

  return (
    <div className="valuation-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← Back</Link>
        <h1>Valuation</h1>
        <p className="page-description">All calculations run on the backend (M3.3/M3.4) — this page only collects inputs and displays results.</p>
      </header>
      <MarketSnapshotCard companyId={id} />
      <Tabs
        items={[
          { key: 'dcf', label: 'DCF', content: <DcfTab companyId={id} /> },
          { key: 'comps', label: 'Comparable Companies', content: <CompsTab companyId={id} /> },
          { key: 'workbench', label: 'Valuation Workbench', content: <WorkbenchTab companyId={id} /> },
        ]}
      />
    </div>
  )
}
