import { Link } from 'react-router-dom'
import type { Citation } from '../../types/dueDiligence'
import './CitationList.css'

export function CitationList({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) {
    return <p className="citation-empty">No citations.</p>
  }
  return (
    <ul className="citation-list">
      {citations.map((c) => (
        <li key={c.chunk_id} className="citation-item">
          <Link to={`/documents/${c.document_id}?chunk=${c.chunk_id}`} className="citation-doc citation-link">
            {c.document_title}
          </Link>
          <span className="citation-meta">
            {c.document_type} · pages {c.page_start}–{c.page_end} · relevance {c.relevance_score.toFixed(2)}
          </span>
          {c.source_reference && <span className="citation-source">{c.source_reference}</span>}
        </li>
      ))}
    </ul>
  )
}
