import { InfoButton } from './ui'

const G = '#10b981', R = '#d13b5a', A = '#d97706', INK = '#1f2937', DIM = '#6b7280'

/** Plain-language example of the three ways the scenario ranges are produced, with small pictures. */
export function ScenarioHelp() {
  return (
    <InfoButton title="How these three scenario methods work">
      <p>Nobody can know the future. So each method <b>replays your portfolio’s own past in a different way, thousands of times</b>, and looks at where the money ends up after the chosen time. Imagine you hold <b>₹10 lakh</b> today.</p>

      <h4>1. Bootstrap resampling — “shuffle real days”</h4>
      <p>Take every real daily result your portfolio had (+1%, −2%, +0.5% …) and put them in a bag. Pull a day out, write it down, put it back, and repeat for a whole year. Each pull-through is one possible year.</p>
      <svg viewBox="0 0 700 150" role="img" aria-label="Real daily results are drawn at random to build different years">
        {[['+1%', G], ['−2%', R], ['+0.5%', G], ['−1%', R], ['+3%', G], ['0%', DIM]].map(([t, c], i) => (
          <g key={i}><rect x={20 + i * 52} y={50} width={44} height={44} rx={8} fill="#fff" stroke={c} strokeWidth={2} /><text x={42 + i * 52} y={77} textAnchor="middle" fontSize={13} fontWeight={700} fill={c}>{t}</text></g>
        ))}
        <text x={20} y={36} fontSize={12} fill={INK}>Bag of your real days</text>
        <path d="M345 72 H395" stroke={INK} strokeWidth={2} markerEnd="url(#ah)" /><defs><marker id="ah" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 L8 4 L0 8z" fill={INK} /></marker></defs>
        <text x={400} y={36} fontSize={12} fill={INK}>Pull days at random → many different years</text>
        <polyline points="400,100 440,86 480,96 520,70 560,78 600,52 680,44" fill="none" stroke={G} strokeWidth={2.2} />
        <polyline points="400,100 440,108 480,96 520,112 560,100 600,118 680,104" fill="none" stroke={R} strokeWidth={2.2} />
        <polyline points="400,100 440,94 480,84 520,92 560,80 600,86 680,76" fill="none" stroke={A} strokeWidth={2.2} />
      </svg>
      <p className="pf-ex">Good for: using only what really happened. Weak spot: it mixes days up, so long calm or stormy spells are lost.</p>

      <h4>2. Monte Carlo (correlated) — “roll the dice with your portfolio’s habits”</h4>
      <p>Measure three habits from history: the <b>average</b> daily move, how much it <b>wiggles</b> (volatility), and how your stocks <b>move together</b> (correlation). Then roll computer dice to invent thousands of new years that behave the same way.</p>
      <svg viewBox="0 0 700 170" role="img" aria-label="Many invented paths fan out from today's value">
        <circle cx={60} cy={85} r={5} fill={INK} /><text x={30} y={110} fontSize={12} fill={INK}>Today</text>
        {[[-62, G], [-34, G], [-8, A], [14, A], [38, R], [64, R], [-48, G], [26, A], [52, R]].map(([d, c], i) => (
          <path key={i} d={`M60 85 C 200 ${85 + (d as number) * 0.15}, 330 ${85 + (d as number) * 0.6}, 560 ${85 + (d as number)}`} fill="none" stroke={c as string} strokeWidth={1.8} opacity={0.85} />
        ))}
        <text x={470} y={142} fontSize={12} fill={INK}>Most paths end near the middle,</text><text x={470} y={158} fontSize={12} fill={INK}>few at the extremes</text>
      </svg>
      <p className="pf-ex">Good for: smooth, plenty of variety. Weak spot: it assumes the future wiggles like the past, and real crashes are usually rougher than the dice.</p>

      <h4>3. Historical rolling windows — “what if next year looks like year X?”</h4>
      <p>Slide a one-year window along your real history, one day at a time. Each window answers: “if the next year repeated that exact stretch, where would I end?”</p>
      <svg viewBox="0 0 700 120" role="img" aria-label="A window slides along the real price history">
        <polyline points="20,90 80,70 140,80 200,50 260,64 320,36 380,60 440,44 500,70 560,40 620,52 680,30" fill="none" stroke={INK} strokeWidth={2} />
        {[[40, G], [190, A], [340, R]].map(([x, c], i) => <rect key={i} x={x as number} y={14} width={150} height={92} rx={8} fill={c as string} opacity={0.14} stroke={c as string} strokeWidth={1.5} />)}
        <text x={46} y={32} fontSize={11} fill={INK}>window 1</text><text x={196} y={32} fontSize={11} fill={INK}>window 2</text><text x={346} y={32} fontSize={11} fill={INK}>window 3 …</text>
      </svg>
      <p className="pf-ex">Good for: real sequences, including crashes and recoveries. Weak spot: only as many outcomes as history allows, and they overlap.</p>

      <h4>How to read bull, base and bear</h4>
      <p>All the simulated years are sorted from worst to best. The bars show <b>where chunks of them fall</b>:</p>
      <svg viewBox="0 0 700 150" role="img" aria-label="Distribution of outcomes split into bear, base and bull bands">
        <path d="M20 120 C 120 118 170 40 350 30 C 530 40 580 118 680 120 Z" fill="#e5efe9" />
        <path d="M110 120 C 140 112 160 82 190 64 L190 120Z" fill={R} opacity={0.75} />
        <path d="M250 120 L250 36 C 320 28 380 28 450 36 L450 120Z" fill={A} opacity={0.6} />
        <path d="M510 120 L510 62 C 540 82 560 112 590 120Z" fill={G} opacity={0.75} />
        <line x1={20} y1={120} x2={680} y2={120} stroke={INK} />
        <line x1={350} y1={14} x2={350} y2={120} stroke={INK} strokeWidth={2} strokeDasharray="4 3" />
        <text x={350} y={11} textAnchor="middle" fontSize={11} fill={INK}>today ₹10L</text>
        <text x={150} y={138} textAnchor="middle" fontSize={11} fill={R}>Bear: unlucky 5–20%</text>
        <text x={350} y={138} textAnchor="middle" fontSize={11} fill={A}>Base: the middle half</text>
        <text x={550} y={138} textAnchor="middle" fontSize={11} fill={G}>Bull: lucky 80–95%</text>
      </svg>
      <p className="pf-ex"><b>Example:</b> “Base ₹9.4L – ₹13L” means that in half of the simulated years you ended between those two numbers. “Chance of ending below today 44%” means 44 of every 100 simulated years finished under ₹10.75L.</p>
      <p className="pf-dim">These are model estimates from past behaviour, not forecasts or advice. The 5% best and 5% worst years are left out of the bands on purpose, so no band shows the very extremes.</p>
    </InfoButton>
  )
}
