import type { CSSProperties } from 'react'
import { ENTRY_CONFIG, type EntryTarget } from './data'

export type EntryPhase = 'idle' | 'collapsing' | 'stages' | 'handoff'

/**
 * The cinematic hand-off into the workspace. While the static terminal converges on the gateway, a dark field opens
 * outward from the gateway itself; then the pipeline MARKET -> COMPANY -> VALUATION -> DUE DILIGENCE -> DEALROOM AI
 * plays at the centre of the screen, and the screen fades to black before routing to /deal-room.
 * LandingPage drives `phase`/`stage`; this component only renders.
 */
export function EntryTransition({ phase, stage, origin, onSkip, target }: { phase: EntryPhase; stage: number; origin: { x: number; y: number }; onSkip: () => void; target: EntryTarget }) {
  if (phase === 'idle') return null
  const cfg = ENTRY_CONFIG[target]
  const ENTRY_STAGES = cfg.stages
  const current = ENTRY_STAGES[Math.min(stage, ENTRY_STAGES.length - 1)]
  const showStages = phase === 'stages' || phase === 'handoff'
  const isFinal = stage >= ENTRY_STAGES.length - 1
  const style = { '--gx': `${origin.x}px`, '--gy': `${origin.y}px` } as CSSProperties

  return (
    <div className={`lp-entry lp-entry-${phase}`} style={style} role="dialog" aria-modal="true" aria-label={cfg.label} onClick={onSkip}>
      <div className="lp-entry-core" />
      <div className="lp-entry-ring" />

      {showStages && (
        <div className="lp-entry-stage">
          <div className="lp-entry-kicker">{isFinal ? cfg.finalKicker : cfg.kicker}</div>
          <h2 key={stage} className={`lp-entry-title ${isFinal ? 'lp-entry-title-final' : ''}`}>{current.title}</h2>
          <div key={`d${stage}`} className="lp-entry-detail">{current.detail}</div>

          <ol className="lp-entry-steps" aria-hidden="true">
            {ENTRY_STAGES.map((s, i) => (
              <li key={s.title} className={i < stage ? 'is-done' : i === stage ? 'is-active' : ''}>
                <span className="lp-entry-node" />
                <span className="lp-entry-step-label">{s.title}</span>
              </li>
            ))}
          </ol>
          <div className="lp-entry-progress"><div style={{ width: `${((stage + 1) / ENTRY_STAGES.length) * 100}%` }} /></div>
          <div className="lp-entry-skip">Press Esc or click to skip</div>
        </div>
      )}
    </div>
  )
}
