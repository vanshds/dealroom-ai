import { useRef, useState } from 'react'
import { analyzeResearchDocument, type DocAnalysis, type DocEvidence, type DocumentResult } from '../lib/api/portfolioResearch'
import { Card, ErrorBox, Loading } from './ui'

const ACCEPT = '.pdf,.docx,.txt,.md,.vtt,.srt,.mp3,.wav,.m4a,.mp4,.webm,.ogg,.flac'
const AUDIO = /\.(mp3|wav|m4a|mp4|webm|ogg|flac)$/i

function Evidence({ items }: { items: DocEvidence[] }) {
  if (!items.length) return <div className="pf-dim">Nothing found in the document.</div>
  return <>{items.map((e, i) => (
    <div key={i} style={{ marginBottom: 8 }}>{e.point}{e.quote && <div className="pf-dim" style={{ fontSize: 12, borderLeft: '2px solid var(--pf-line)', paddingLeft: 8, marginTop: 2 }}>“{e.quote}” <span className="pf-tag positive">verified in document</span></div>}</div>
  ))}</>
}

function Result({ r }: { r: DocumentResult }) {
  const a: DocAnalysis | null = r.analysis
  return (
    <>
      <p className="pf-note">{r.filename} · {r.kind} · {r.words.toLocaleString()} words{r.quote_check ? ` · ${r.quote_check.verified} of ${r.quote_check.checked} quotes verified verbatim, ${r.quote_check.removed} dropped` : ''}{r.model ? ` · ${r.model}` : ''}</p>
      {r.warnings.map((w, i) => <div key={i} className="pf-gap"><b>Note</b> — {w}</div>)}
      {!a && <div className="pf-gap"><b>{r.state}</b> — {r.note}</div>}
      {a && (
        <>
          <Card title={`${a.document_type || 'Document'} — ${a.company_and_period || ''}`}><ul className="pf-ul">{a.executive_summary.map((t, i) => <li key={i}>{t}</li>)}</ul></Card>
          <div className="pf-grid2">
            <Card title="Reported results"><Evidence items={a.reported_results} /></Card>
            <Card title="Guidance & outlook"><Evidence items={a.guidance_and_outlook} /></Card>
            <Card title="Growth drivers"><Evidence items={a.growth_drivers} /></Card>
            <Card title="Margins & costs"><Evidence items={a.margins_and_costs} /></Card>
            <Card title="Cash flow & capital allocation"><Evidence items={a.cash_flow_and_capital_allocation} /></Card>
            <Card title="Risks & red flags"><Evidence items={a.risks_and_red_flags} /></Card>
          </div>
          <Card title="Management tone">
            <p style={{ marginTop: 0 }}>{a.management_tone}</p>
            <div className="pf-grid2">
              <div><b>Confidence signals</b><Evidence items={a.confidence_signals} /></div>
              <div><b>Hedging signals</b><Evidence items={a.hedging_signals} /></div>
            </div>
          </Card>
          {a.qa_highlights.length > 0 && (
            <Card title="Q&A — did management answer?">
              {a.qa_highlights.map((q, i) => (
                <div key={i} style={{ marginBottom: 10 }}>
                  <span className={`pf-tag ${q.assessment === 'direct' ? 'positive' : q.assessment === 'evasive' ? 'negative' : ''}`}>{q.assessment.toUpperCase()}</span> <b>{q.analyst_question}</b>
                  <div>{q.management_response}</div>
                  {q.quote && <div className="pf-dim" style={{ fontSize: 12 }}>“{q.quote}”</div>}
                </div>
              ))}
            </Card>
          )}
          <div className="pf-grid2">
            <Card title="Supports the thesis"><Evidence items={a.supports_the_thesis} /></Card>
            <Card title="Challenges the thesis"><Evidence items={a.challenges_the_thesis} /></Card>
            <Card title="Questions for management"><ul className="pf-ul">{a.questions_for_management.map((t, i) => <li key={i}>{t}</li>)}</ul></Card>
            <Card title="Items to monitor"><ul className="pf-ul">{a.items_to_monitor.map((t, i) => <li key={i}>{t}</li>)}</ul></Card>
          </div>
          {a.not_covered.length > 0 && <p className="pf-note">Not covered by this document: {a.not_covered.join('; ')}.</p>}
        </>
      )}
      <p className="pf-note">{r.disclosure}</p>
    </>
  )
}

export function DocumentAnalysis({ symbol, company }: { symbol: string; company: string }) {
  const [file, setFile] = useState<File | null>(null)
  const [focus, setFocus] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [res, setRes] = useState<DocumentResult | null>(null)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const run = () => {
    if (!file) return
    setBusy(true); setErr(null); setRes(null)
    analyzeResearchDocument(symbol, file, company, focus).then(setRes).catch((e) => setErr(e.message)).finally(() => setBusy(false))
  }
  return (
    <Card title="Attach an earnings call, filing or recording for analysis">
      <p className="pf-note" style={{ marginTop: 0 }}>Attach a downloaded earnings-call transcript, annual/quarterly report, broker note or call recording. You get a CFA-style breakdown: results, guidance, drivers, margins, cash allocation, management tone, Q&A quality, risks and what to monitor. Quotes are checked against your file. Nothing is saved.</p>
      <div
        className="pf-hit" style={{ cursor: 'pointer', justifyContent: 'center', padding: 18, borderStyle: 'dashed', background: over ? 'var(--pf-panel2)' : undefined }}
        onClick={() => input.current?.click()} onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) setFile(f) }}
      >
        {file ? <span><b>{file.name}</b> <span className="pf-dim">({(file.size / 1048576).toFixed(1)} MB)</span></span> : <span className="pf-dim">Drop a file here or click to browse — PDF, Word, TXT/VTT/SRT, MP3/WAV/M4A/MP4</span>}
        <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </div>
      <input className="pf-input" style={{ marginTop: 8 }} placeholder="Optional focus — e.g. margins, China, capex, guidance changes" value={focus} onChange={(e) => setFocus(e.target.value)} maxLength={300} />
      <div style={{ marginTop: 8 }}><button className="pf-btn primary" disabled={!file || busy} onClick={run}>{busy ? 'ANALYSING…' : 'ANALYSE DOCUMENT'}</button></div>
      {file && AUDIO.test(file.name) && <p className="pf-note">Audio is transcribed first, which can take a few minutes. Files over about 25 MB may be rejected by the transcription service.</p>}
      {busy && <Loading what="Reading the document and preparing the analysis (long documents are analysed in parts)" />}
      {err && <ErrorBox message={err} retry={run} />}
      {res && <Result r={res} />}
    </Card>
  )
}
