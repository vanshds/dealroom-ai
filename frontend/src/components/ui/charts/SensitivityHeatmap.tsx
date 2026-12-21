import { formatCurrencyCompact, formatPercent } from '../../../lib/financialFormat'
import type { SensitivityCell } from '../../../types/valuation'
import './charts.css'

/** WACC x terminal-growth DCF sensitivity grid. Color intensity scales with
 * enterprise value within the ACTUAL computed range - never a fixed palette
 * that would imply a value outside what was actually calculated. A cell
 * with a genuine calculation error shows its error, never a blank or a
 * fabricated number. */
export function SensitivityHeatmap({ cells }: { cells: SensitivityCell[] }) {
  if (cells.length === 0) return <p className="chart-unavailable">No sensitivity data.</p>

  const waccValues = [...new Set(cells.map((c) => c.wacc))].sort((a, b) => Number(a) - Number(b))
  const growthValues = [...new Set(cells.map((c) => c.terminal_growth))].sort((a, b) => Number(a) - Number(b))

  const validEvs = cells.map((c) => (c.enterprise_value ? Number(c.enterprise_value) : null)).filter((v): v is number => v !== null)
  const min = Math.min(...validEvs)
  const max = Math.max(...validEvs)
  const span = max - min || 1

  function cellFor(wacc: string, growth: string) {
    return cells.find((c) => c.wacc === wacc && c.terminal_growth === growth)
  }

  return (
    <table className="chart-heatmap">
      <thead>
        <tr>
          <th>WACC \ Terminal growth</th>
          {growthValues.map((g) => (
            <th key={g}>{formatPercent(g)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {waccValues.map((w) => (
          <tr key={w}>
            <th>{formatPercent(w)}</th>
            {growthValues.map((g) => {
              const cell = cellFor(w, g)
              const ev = cell?.enterprise_value ? Number(cell.enterprise_value) : null
              const intensity = ev !== null ? (ev - min) / span : 0
              return (
                <td
                  key={g}
                  style={ev !== null ? { backgroundColor: `rgba(37, 99, 235, ${0.08 + intensity * 0.42})` } : undefined}
                  title={cell?.error ?? undefined}
                >
                  {ev !== null ? formatCurrencyCompact(ev) : <span className="chart-unavailable">{cell?.error ?? '—'}</span>}
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
