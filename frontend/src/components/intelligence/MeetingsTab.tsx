import { useEffect, useRef, useState } from 'react'
import { Card } from '../ui/Card'
import { EmptyState, ErrorState, LoadingState } from '../ui/StateViews'
import {
  getMeeting,
  listMeetings,
  meetingAction,
  renameSpeakers,
  submitTranscript,
  updateOpenRequest,
  uploadMeetingAudio,
} from '../../lib/api/dealIntelligence'
import type { Meeting, MeetingDetail, OpenRequestStatus } from '../../types/dealIntelligence'
import { AIStateBadge, AIStateNotice, CitationItem, formatSeconds, label, SeverityBadge, Stat } from './shared'

const STATUSES: OpenRequestStatus[] = ['OPEN', 'ANSWERED', 'PARTIALLY_ANSWERED', 'DISMISSED']

function NewMeeting({ dealId, onCreated }: { dealId: number; onCreated: (detail: MeetingDetail) => void }) {
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [useAi, setUseAi] = useState(true)
  const [busy, setBusy] = useState<'audio' | 'text' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  async function submit(kind: 'audio' | 'text') {
    setError(null)
    if (!title.trim()) return setError('Give the meeting a title.')
    setBusy(kind)
    try {
      if (kind === 'text') {
        if (!text.trim()) throw new Error('Paste a transcript first.')
        onCreated(await submitTranscript(dealId, title.trim(), text, useAi))
      } else {
        const file = fileRef.current?.files?.[0]
        if (!file) throw new Error('Choose an audio file (MP3, WAV, M4A or MP4).')
        onCreated(await uploadMeetingAudio(dealId, title.trim(), file, useAi))
      }
      setText('')
      if (fileRef.current) fileRef.current.value = ''
    } catch (err) {
      const detail = (err as { detail?: unknown }).detail
      setError(typeof detail === 'string' ? detail : err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card title="Add a management meeting">
      <div className="intel-form">
        <input type="text" placeholder="Meeting title (e.g. Management call 1)" value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Meeting title" />
        <div className="intel-toolbar">
          <input type="file" accept=".mp3,.wav,.m4a,.mp4,audio/*" ref={fileRef} aria-label="Audio file" />
          <button className="intel-btn intel-btn-primary" onClick={() => submit('audio')} disabled={busy !== null}>{busy === 'audio' ? 'Transcribing…' : 'Transcribe & analyse audio'}</button>
        </div>
        <textarea placeholder={'…or paste a transcript\nCFO [00:10]: Revenue was $10 billion in FY2025.\nBuyer [00:25]: What is the churn rate?'} value={text} onChange={(e) => setText(e.target.value)} aria-label="Transcript text" />
        <div className="intel-toolbar">
          <button className="intel-btn" onClick={() => submit('text')} disabled={busy !== null}>{busy === 'text' ? 'Analysing…' : 'Analyse transcript'}</button>
          <label><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI executive summary</label>
        </div>
        {error && <ErrorState description={error} />}
      </div>
    </Card>
  )
}

function MeetingView({ detail, dealId, onRefresh }: { detail: MeetingDetail; dealId: number; onRefresh: () => void }) {
  const { meeting, segments, claims, open_requests } = detail
  const summary = meeting.summary
  const [message, setMessage] = useState<string | null>(null)
  const speakers = [...new Set(segments.map((s) => s.speaker))]
  const [names, setNames] = useState<Record<string, string>>(meeting.speaker_map ?? {})

  async function act(action: string, targetId?: number) {
    const result = await meetingAction(dealId, meeting.id, action, targetId)
    setMessage(result.detail ?? `Saved (${result.persisted}).`)
    onRefresh()
  }

  const flagged = summary.claims_requiring_verification ?? []
  return (
    <div>
      <AIStateNotice state={meeting.state} error={meeting.error} />
      {meeting.state === 'PROVIDER_ERROR' && <p className="intel-muted">No transcript was produced, so nothing below was extracted. Nothing was invented.</p>}
      {message && <div className="intel-notice" role="status">{message}</div>}

      {segments.length > 0 && (
        <>
          <div className="intel-stats">
            <Stat label="Segments" value={segments.length} />
            <Stat label="Figure claims" value={claims.length} />
            <Stat label="Need verification" value={flagged.length} tone={flagged.length ? 'warn' : undefined} />
            <Stat label="Conflicts" value={(summary.contradictions ?? []).length} tone={(summary.contradictions ?? []).length ? 'danger' : undefined} />
            <Stat label="Open requests" value={open_requests.filter((r) => r.status === 'OPEN').length} />
            <Stat label="New risk statements" value={(summary.new_risks ?? []).length} />
          </div>

          <Card title="1. Executive summary" actions={<span className="intel-chip">{summary.summary_source === 'ai' ? 'AI summary' : 'Deterministic summary'}</span>}>
            <p>{summary.executive_summary}</p>
            {(summary.key_topics ?? []).map((t) => <span key={t} className="intel-chip">{label(t)}</span>)}
            <div className="intel-actions">
              <button className="intel-btn" onClick={() => act('update_deal_analyst')} disabled={meeting.included_in_analyst}>
                {meeting.included_in_analyst ? 'Included in Deal Analyst ✓' : 'Update Deal Analyst'}
              </button>
            </div>
          </Card>

          {flagged.length > 0 && (
            <Card title="3. Claims requiring verification">
              {flagged.map((c, i) => (
                <div key={i} className="intel-finding intel-finding-medium">
                  <h4>Management claim requires verification</h4>
                  <p>“{c.quote}” <span className="intel-muted">— {c.speaker}, {formatSeconds(c.timestamp)}</span></p>
                  <div className="intel-list-title">Historical evidence ({label(c.metric)} trend: {c.historical_trend})</div>
                  <ul className="intel-list">{c.series.map((p) => <li key={p.period}>{p.period}: {p.display ?? p.value} <span className="intel-muted">({p.source})</span></li>)}</ul>
                  {c.suggested_question && <p><strong>Suggested question:</strong> {c.suggested_question}</p>}
                </div>
              ))}
            </Card>
          )}

          {(summary.contradictions ?? []).length > 0 && (
            <Card title="4. Contradictions with documents / database">
              {(summary.contradictions ?? []).map((c) => (
                <div key={c.id} className="intel-finding intel-finding-high">
                  <div className="intel-finding-head"><SeverityBadge severity={c.severity} /><strong>{label(c.metric)}{c.period ? ` · ${c.period}` : ''}</strong></div>
                  <div className="intel-split">
                    {c.comparison.map((r) => (
                      <div key={r.claim_id} className="intel-split-card">
                        <div className="intel-big">{r.display}</div>
                        <div>{r.source}</div>
                        {r.citation && <ul className="intel-citation-list"><CitationItem citation={r.citation} /></ul>}
                      </div>
                    ))}
                  </div>
                  {c.follow_up_question && <p><strong>Follow-up:</strong> {c.follow_up_question}</p>}
                </div>
              ))}
            </Card>
          )}

          <Card title={`5. Open requests (${open_requests.length})`}>
            {open_requests.length === 0 ? <EmptyState title="No unanswered questions or promised documents detected" /> : (
              <table className="intel-table">
                <thead><tr><th>Question / request</th><th>Owner</th><th>At</th><th>Category</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                  {open_requests.map((r) => (
                    <tr key={r.id}>
                      <td>{r.question}{r.source_text && r.source_text !== r.question && <div className="intel-muted intel-small">“{r.source_text}”</div>}</td>
                      <td>{r.owner ?? '—'}</td>
                      <td>{formatSeconds(r.source_timestamp)}</td>
                      <td>{r.category ? label(r.category) : '—'}</td>
                      <td>
                        <select value={r.status} aria-label="Request status" onChange={async (e) => { await updateOpenRequest(dealId, r.id, e.target.value as OpenRequestStatus); onRefresh() }}>
                          {STATUSES.map((s) => <option key={s} value={s}>{label(s.toLowerCase())}</option>)}
                        </select>
                      </td>
                      <td>
                        <div className="intel-actions" style={{ marginTop: 0 }}>
                          <button className="intel-btn" disabled={r.sent_to_dd} onClick={() => act('send_to_dd', r.id)}>{r.sent_to_dd ? 'Sent to DD ✓' : 'Send to DD'}</button>
                          <button className="intel-btn" disabled={r.is_management_question} onClick={() => act('add_management_question', r.id)}>{r.is_management_question ? 'Added ✓' : 'Add Management Question'}</button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>

          <Card title={`2. Management claims with figures (${claims.length})`}>
            {claims.length === 0 ? <EmptyState title="No figure claims in this meeting" /> : (
              <table className="intel-table">
                <thead><tr><th>Status</th><th>Metric</th><th>Value</th><th>Said at</th><th>Reference values</th><th /></tr></thead>
                <tbody>
                  {(summary.claim_checks ?? []).map((c) => (
                    <tr key={c.claim_id}>
                      <td><span className={`intel-badge intel-class-${c.status === 'verified' ? 'low' : c.status === 'conflicting' ? 'high' : 'medium'}`}>{c.status}</span></td>
                      <td>{c.metric_label}</td>
                      <td>{c.display ?? c.value}</td>
                      <td>{c.speaker} · {c.timestamp}<div className="intel-muted intel-small">“{c.quote}”</div></td>
                      <td className="intel-small">
                        {c.reference_values.length ? c.reference_values.map((r, i) => <div key={i}>{r.source}: {r.display ?? r.value}{r.period ? ` (${r.period})` : ''}</div>) : <span className="intel-muted">no other source</span>}
                        {c.document_evidence.slice(0, 1).map((d) => <div key={d.chunk_id} className="intel-muted">Related passage: {d.document_title} p.{d.page_start}</div>)}
                      </td>
                      <td><button className="intel-btn" onClick={() => act('add_to_deal_truth', c.claim_id)}>Add to Deal Truth</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>

          <div className="intel-grid-2">
            <Card title="6. New DD risks">
              {(summary.new_risks ?? []).length === 0 ? <EmptyState title="None detected" /> : (
                <ul className="intel-list">{(summary.new_risks ?? []).map((r, i) => <li key={i}>“{r.quote}” <span className="intel-muted">— {r.speaker}, {formatSeconds(r.timestamp)}</span></li>)}</ul>
              )}
            </Card>
            <Card title="7–8. Information gaps & follow-up questions">
              {(summary.follow_up_questions ?? []).length === 0 && (summary.new_information_gaps ?? []).length === 0 ? <EmptyState title="None" /> : (
                <ul className="intel-list">{[...new Set([...(summary.new_information_gaps ?? []), ...(summary.follow_up_questions ?? [])])].map((q, i) => <li key={i}>{q}</li>)}</ul>
              )}
            </Card>
            <Card title="9. Financial metrics mentioned">
              {(summary.financial_metrics_mentioned ?? []).length === 0 ? <EmptyState title="None" /> : (
                <ul className="intel-list">{(summary.financial_metrics_mentioned ?? []).map((m, i) => <li key={i}>{m.label}: {m.display ?? m.value}{m.period ? ` (${m.period})` : ''} <span className="intel-muted">@ {m.timestamp}</span></li>)}</ul>
              )}
            </Card>
            <Card title="10. Deal assumptions mentioned">
              {(summary.deal_assumptions_mentioned ?? []).length === 0 ? <EmptyState title="None" /> : (
                <ul className="intel-list">{(summary.deal_assumptions_mentioned ?? []).map((m, i) => <li key={i}>{m.label} ({m.kind}): {m.display ?? m.value} <span className="intel-muted">@ {m.timestamp}</span></li>)}</ul>
              )}
            </Card>
          </div>

          <Card title="Transcript">
            {speakers.length > 0 && (
              <div className="intel-toolbar">
                <span className="intel-muted">Rename speakers:</span>
                {speakers.map((s) => (
                  <label key={s}>{s}
                    <input type="text" value={names[s] ?? ''} placeholder={s} onChange={(e) => setNames({ ...names, [s]: e.target.value })} />
                  </label>
                ))}
                <button className="intel-btn" onClick={async () => { await renameSpeakers(dealId, meeting.id, names); onRefresh() }}>Save names</button>
              </div>
            )}
            {(summary.warnings ?? []).map((w, i) => <p key={i} className="intel-muted">{w}</p>)}
            <div className="intel-transcript">
              {segments.map((s) => (
                <div key={s.id} className="intel-segment">
                  <span className="intel-segment-time">{formatSeconds(s.start_seconds)}</span>
                  <span className="intel-segment-speaker">{s.display_speaker}</span>
                  <span>{s.text}{s.topic && <span className="intel-chip">{label(s.topic)}</span>}</span>
                </div>
              ))}
            </div>
          </Card>
        </>
      )}
    </div>
  )
}

export function MeetingsTab({ dealId, onChanged }: { dealId: number; onChanged: () => void }) {
  const [meetings, setMeetings] = useState<Meeting[] | null>(null)
  const [detail, setDetail] = useState<MeetingDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function load(selectId?: number) {
    try {
      const list = await listMeetings(dealId)
      setMeetings(list)
      const id = selectId ?? detail?.meeting.id ?? list[0]?.id
      if (id) setDetail(await getMeeting(dealId, id))
    } catch {
      setError('Could not load meetings.')
    }
  }

  useEffect(() => { void load() }, [dealId]) // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <ErrorState description={error} />
  if (!meetings) return <LoadingState label="Loading meetings…" />

  return (
    <div>
      <NewMeeting dealId={dealId} onCreated={(d) => { setDetail(d); void load(d.meeting.id); onChanged() }} />
      {meetings.length > 1 && (
        <div className="intel-toolbar">
          <label>Meeting
            <select value={detail?.meeting.id} onChange={(e) => void load(Number(e.target.value))}>
              {meetings.map((m) => <option key={m.id} value={m.id}>{m.title} · {m.state}</option>)}
            </select>
          </label>
          {detail && <AIStateBadge state={detail.meeting.state} />}
        </div>
      )}
      {!detail ? (
        <EmptyState title="No meetings yet" description="Upload a recording or paste a transcript to extract claims, open requests and risks." />
      ) : (
        <MeetingView detail={detail} dealId={dealId} onRefresh={() => { void load(detail.meeting.id); onChanged() }} />
      )}
    </div>
  )
}
