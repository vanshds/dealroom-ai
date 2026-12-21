import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { DataTable, type DataTableColumn } from '../components/ui/DataTable'
import { ErrorState, LoadingState, SuccessToast } from '../components/ui/StateViews'
import { ApiError, getCompany, listDocuments, processDocument, uploadDocument } from '../lib/api'
import { formatDateTime } from '../lib/financialFormat'
import type { Company } from '../types/company'
import type { DealDocument, DocumentType } from '../types/documents'
import './DocumentCenterPage.css'

const DOCUMENT_TYPES: DocumentType[] = [
  'annual_report', 'earnings_call', 'investor_presentation', 'merger_agreement',
  'management_presentation', 'due_diligence', 'other',
]

export function DocumentCenterPage() {
  const { companyId } = useParams<{ companyId: string }>()
  const id = Number(companyId)
  const [company, setCompany] = useState<Company | null>(null)
  const [documents, setDocuments] = useState<DealDocument[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [documentType, setDocumentType] = useState<DocumentType>('other')
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [toast, setToast] = useState<string | null>(null)
  const [processingId, setProcessingId] = useState<number | null>(null)

  function reload() {
    Promise.all([getCompany(id), listDocuments({ company_id: id, page_size: 100 })])
      .then(([c, docs]) => {
        setCompany(c)
        setDocuments(docs.items)
        setState('ready')
      })
      .catch(() => setState('error'))
  }

  useEffect(() => {
    if (!id) return
    setState('loading')
    reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault()
    if (!file) return
    setUploadError(null)
    setUploading(true)
    try {
      await uploadDocument({ file, companyId: id, documentType, title: title.trim() || file.name, source: 'manual_upload' })
      setFile(null)
      setTitle('')
      setToast('Document uploaded.')
      reload()
    } catch (err) {
      setUploadError(err instanceof ApiError ? err.message : 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  async function handleProcess(documentId: number) {
    setProcessingId(documentId)
    try {
      await processDocument(documentId)
      setToast('Document processed.')
      reload()
    } catch (err) {
      setUploadError(err instanceof ApiError ? err.message : 'Processing failed.')
    } finally {
      setProcessingId(null)
    }
  }

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 3000)
    return () => clearTimeout(t)
  }, [toast])

  if (state === 'loading') return <LoadingState label="Loading documents…" />
  if (state === 'error') return <ErrorState description="Could not load documents." />

  const columns: DataTableColumn<DealDocument>[] = [
    { key: 'title', header: 'Title', render: (d) => <Link to={`/companies/${id}/documents/${d.id}`}>{d.title}</Link> },
    { key: 'type', header: 'Type', render: (d) => d.document_type },
    { key: 'status', header: 'Status', render: (d) => <span className={`doc-status doc-status-${d.status}`}>{d.status}</span> },
    { key: 'file', header: 'File', render: (d) => d.file_name },
    { key: 'source', header: 'Source', render: (d) => d.source ?? '—' },
    { key: 'uploaded', header: 'Uploaded', render: (d) => formatDateTime(d.uploaded_at) },
    {
      key: 'actions',
      header: 'Actions',
      render: (d) =>
        d.status === 'uploaded' || d.status === 'failed' ? (
          <button className="link-button" onClick={() => handleProcess(d.id)} disabled={processingId === d.id}>
            {processingId === d.id ? 'Processing…' : 'Process'}
          </button>
        ) : (
          <Link to={`/companies/${id}/documents/${d.id}`}>View</Link>
        ),
    },
  ]

  return (
    <div className="document-center-page">
      <header className="page-header">
        <Link to={`/companies/${id}`} className="back-link">← {company?.legal_name ?? 'Company'}</Link>
        <h1>Document Center</h1>
        <p className="page-description">Upload, process, and inspect due diligence documents (PDF, TXT, DOCX).</p>
      </header>

      {toast && <SuccessToast message={toast} />}

      <Card title="Upload a document">
        <form className="upload-form" onSubmit={handleUpload}>
          <input type="file" accept=".pdf,.txt,.docx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <input type="text" placeholder="Title (optional)" value={title} onChange={(e) => setTitle(e.target.value)} />
          <select value={documentType} onChange={(e) => setDocumentType(e.target.value as DocumentType)}>
            {DOCUMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <button type="submit" className="primary-button" disabled={!file || uploading}>{uploading ? 'Uploading…' : 'Upload'}</button>
        </form>
        {uploadError && <p className="error-message">{uploadError}</p>}
      </Card>

      <Card title={`Documents (${documents.length})`}>
        <DataTable columns={columns} rows={documents} getRowKey={(d) => d.id} emptyLabel="No documents uploaded yet." />
      </Card>
    </div>
  )
}
