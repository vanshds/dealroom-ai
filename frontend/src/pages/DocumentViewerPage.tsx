import { useEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { Tabs } from '../components/ui/Tabs'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/StateViews'
import { getDocument, getDocumentChunks, getDocumentPages } from '../lib/api'
import { formatDateTime } from '../lib/financialFormat'
import type { DealDocument, DocumentChunkRead, DocumentPageRead } from '../types/documents'
import './DocumentViewerPage.css'

export function DocumentViewerPage() {
  const { documentId } = useParams<{ companyId?: string; documentId: string }>()
  const [searchParams] = useSearchParams()
  const highlightedChunkId = searchParams.get('chunk') ? Number(searchParams.get('chunk')) : null
  const id = Number(documentId)
  const [document, setDocument] = useState<DealDocument | null>(null)
  const [pages, setPages] = useState<DocumentPageRead[]>([])
  const [chunks, setChunks] = useState<DocumentChunkRead[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const highlightedRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (state === 'ready' && highlightedChunkId !== null) {
      highlightedRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }, [state, highlightedChunkId])

  useEffect(() => {
    if (!id) return
    let cancelled = false
    setState('loading')
    getDocument(id)
      .then((doc) => {
        if (cancelled) return
        setDocument(doc)
        if (doc.status === 'processed') {
          return Promise.all([getDocumentPages(id), getDocumentChunks(id)]).then(([p, c]) => {
            if (cancelled) return
            setPages(p)
            setChunks(c)
          })
        }
      })
      .then(() => !cancelled && setState('ready'))
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [id])

  if (state === 'loading') return <LoadingState label="Loading document…" />
  if (state === 'error' || !document) return <ErrorState description="Could not load this document." />

  return (
    <div className="document-viewer-page">
      <header className="page-header">
        <Link to={`/companies/${document.company_id}/documents`} className="back-link">← Documents</Link>
        <h1>{document.title}</h1>
        <p className="page-description">
          Document <span className="chain-arrow">→</span> Page <span className="chain-arrow">→</span> Chunk — every chunk below traces back to its exact page in this document.
        </p>
      </header>

      <Card title="Metadata">
        <dl className="metadata-grid">
          <div><dt>Type</dt><dd>{document.document_type}</dd></div>
          <div><dt>Status</dt><dd><span className={`doc-status doc-status-${document.status}`}>{document.status}</span></dd></div>
          <div><dt>File</dt><dd>{document.file_name}</dd></div>
          <div><dt>Source</dt><dd>{document.source ?? '—'}</dd></div>
          <div><dt>Source reference</dt><dd className="mono">{document.source_reference ?? '—'}</dd></div>
          <div><dt>Uploaded</dt><dd>{formatDateTime(document.uploaded_at)}</dd></div>
          <div><dt>Processed</dt><dd>{formatDateTime(document.processed_at)}</dd></div>
          {document.failure_reason && <div className="metadata-full"><dt>Failure reason</dt><dd>{document.failure_reason}</dd></div>}
        </dl>
      </Card>

      {document.status !== 'processed' ? (
        <EmptyState
          title={`Document not yet processed (status: ${document.status})`}
          description="Process it from the Document Center to see extracted pages and chunks."
        />
      ) : (
        <Tabs
          defaultKey={highlightedChunkId !== null ? 'chunks' : 'pages'}
          items={[
            {
              key: 'pages',
              label: `Pages (${pages.length})`,
              content: (
                <div className="pages-list">
                  {pages.map((page) => (
                    <Card key={page.id} title={`Page ${page.page_number} (${page.character_count} chars, ${page.extraction_status})`}>
                      <pre className="page-text">{page.text || '(no extractable text on this page)'}</pre>
                    </Card>
                  ))}
                </div>
              ),
            },
            {
              key: 'chunks',
              label: `Chunks (${chunks.length})`,
              content: (
                <div className="pages-list">
                  {chunks.map((chunk) => {
                    const isHighlighted = chunk.id === highlightedChunkId
                    return (
                      <div key={chunk.id} ref={isHighlighted ? highlightedRef : undefined} className={isHighlighted ? 'chunk-highlighted' : undefined}>
                        <Card title={`Chunk ${chunk.chunk_index} — pages ${chunk.page_start}–${chunk.page_end}`}>
                          {isHighlighted && <p className="chunk-cited-badge">← Cited evidence</p>}
                          <p className="chunk-meta">{chunk.character_count} chars · {chunk.token_count ?? '—'} tokens · hash {chunk.chunk_hash.slice(0, 12)}…</p>
                          <pre className="page-text">{chunk.text}</pre>
                        </Card>
                      </div>
                    )
                  })}
                </div>
              ),
            },
          ]}
        />
      )}
    </div>
  )
}
