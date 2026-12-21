# Deal Document Intelligence + RAG Foundation (M6)

> This is **retrieval infrastructure only**. There is no LLM anywhere in
> this milestone, no answer generation, and no OCR. It builds the pipeline
> that a future AI Deal Analyst would sit on top of: upload → extract →
> chunk → embed → store → semantically search. M1-M5's deterministic
> financial engines are untouched and remain entirely separate from this
> document data.

## 1. Architecture

```
Upload (multipart/form-data)
    |
    v
DealDocument metadata (app/models/deal_document.py)
    - company_id, document_type, file_hash, status=uploaded
    - idempotent: same (company_id, file_hash) resolves to the same row
    |
    v
document_storage.py - local filesystem, path = <root>/<company_id>/<sha256>.<ext>
    - deterministic, content-addressed - never derived from user input
    |
    v  POST /documents/{id}/process
    v
document_pipeline_service.py (orchestrates the stages below; status=processing)
    |
    +--> document_extraction_service.py (pypdf / python-docx / utf-8 decode)
    |        -> DocumentPage rows (app/models/document_page.py)
    |
    +--> document_chunking_service.py (deterministic sliding window)
    |        -> DocumentChunk rows (app/models/document_chunk.py)
    |
    +--> embedding_service.py (pluggable provider; "dev" = deterministic, offline)
             -> DocumentEmbedding rows (app/models/document_embedding.py, pgvector)
    |
    v
status=processed (or failed, with failure_reason - never a false "processed")
    |
    v
document_retrieval_service.py - pgvector cosine-distance search, company-scoped
    |
    v
POST /documents/search -> ranked chunks with full provenance
```

## 2. Document lifecycle

`DealDocument.status` moves through exactly one of:

`uploaded -> processing -> processed`
`uploaded -> processing -> failed`

Reprocessing (`POST /documents/{id}/process` again) is **idempotent**: the
pipeline deletes and recreates that document's pages/chunks (embeddings
cascade from chunk deletion via the DB foreign key) rather than appending,
so rerunning a document never duplicates rows and always converges to the
same state a fresh run would produce.

## 3. Supported file types

| MIME type | Extension | Extraction |
|---|---|---|
| `application/pdf` | `.pdf` | `pypdf`, per-page |
| `text/plain` | `.txt` | UTF-8 decode, single page |
| `application/vnd.openxmlformats-officedocument.wordprocessingml.document` | `.docx` | `python-docx`, single page (see limitations) |

Any other MIME type is rejected at upload with `415 Unsupported Media
Type`. Files over `DOCUMENT_MAX_FILE_SIZE` are rejected with `413`.

## 4. Extraction flow

Each supported type maps to a pure function in
`app/services/document_extraction_service.py` that returns a list of
`DocumentPage` (page_number, text, character_count, extraction order
preserved). A page that yields no extractable text is kept with
`character_count=0` and `extraction_status="text"` - it is never dropped
and never fabricated. If a single PDF page raises during extraction, that
page is recorded with `extraction_status="extraction_error"` and the rest
of the document still extracts; if the file cannot be parsed at all (e.g.
corrupt PDF, undecodable text), the whole document is marked `failed` with
the real error as `failure_reason`.

## 5. Chunking strategy

`app/services/document_chunking_service.py` concatenates all pages (in
order) into one string, then slides a fixed-size window
(`DOCUMENT_CHUNK_SIZE` characters) forward by `chunk_size - overlap` each
step (`DOCUMENT_CHUNK_OVERLAP`). This is fully deterministic - the same
input always produces byte-identical chunks and hashes. Every chunk
records the `[page_start, page_end]` range of pages it overlaps, so a
chunk that spans a page boundary still carries complete provenance.
Whitespace-only windows are skipped (no empty chunks). `token_count` is a
whitespace-split word count, not a real tokenizer count for any specific
model - it's an approximation, used only as a rough sizing signal.

## 6. Embedding abstraction

`app/services/embedding_service.py` defines an `EmbeddingProvider`
interface (`embed_batch(texts) -> EmbeddingBatchResult`). The only
implementation today is `DeterministicDevEmbeddingProvider`: it derives a
unit vector from a SHA-256 hash of the text, offline and free of any
external API or credential. It is **not** a semantic embedding model -
identical text always yields an identical vector, but similarity between
different texts is not meaningful beyond exercising storage/retrieval
mechanics deterministically.

Swapping in a real provider (e.g. OpenAI) means adding a new
`EmbeddingProvider` subclass and extending `get_embedding_provider()`'s
dispatch on `EMBEDDING_PROVIDER` - chunking and retrieval code never
change, since they only depend on the interface.

## 7. pgvector retrieval

`document_embeddings.embedding` is a pgvector `VECTOR(384)` column (see
`app/models/document_embedding.py`; 384 matches the default
`EMBEDDING_DIMENSION`), with an HNSW index
(`vector_cosine_ops`) for approximate nearest-neighbor cosine search.
`document_retrieval_service.semantic_search()` joins
`document_chunks -> document_embeddings -> deal_documents`, filters on
`company_id` **in the query itself** (not a post-filter), optionally on
`document_type` / `document_id`, orders by cosine distance ascending with
chunk id as a deterministic tie-breaker, and returns up to `top_k` results
with a similarity score (`1 - cosine_distance`).

## 8. Provenance model

Every row traces back to its source, end to end:

```
Company -> DealDocument -> DocumentPage -> DocumentChunk -> DocumentEmbedding -> RetrievalResult
```

A `RetrievalResult` always carries `document_id`, `chunk_index`,
`page_start`/`page_end`, `document_title`, `document_type`, and
`source_reference` - never just bare text. No document, chunk, or
embedding data is ever written into the SEC financial tables
(`financial_periods`/`financial_statements`/`financial_values`), and no
financial model references a `DealDocument`.

## 9. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DOCUMENT_STORAGE_PATH` | `./data/documents` | Local filesystem root for stored files |
| `DOCUMENT_MAX_FILE_SIZE` | `26214400` (25 MB) | Upload size limit, bytes |
| `DOCUMENT_CHUNK_SIZE` | `1000` | Chunk window size, characters |
| `DOCUMENT_CHUNK_OVERLAP` | `200` | Chunk window overlap, characters |
| `EMBEDDING_PROVIDER` | `dev` | Only `dev` is implemented today |
| `EMBEDDING_MODEL` | `dev-deterministic-v1` | Stored on every embedding row for provenance |
| `EMBEDDING_DIMENSION` | `384` | Must match the `Vector()` column width in the migration |

See `backend/.env.example` for the documented block.

## 10. Known limitations

- **OCR is not implemented.** A scanned-image PDF with no text layer
  extracts as empty pages (`character_count=0`), not an error - this is
  honest, not a crash, but it also means no chunks/embeddings are produced
  for that content.
- **Cloud storage is not implemented.** `document_storage.py` is local
  filesystem only; a production deployment would need an object-storage
  backend behind the same interface.
- **LLM/RAG answer generation is not implemented.** This milestone stops
  at ranked chunk retrieval. Turning retrieved chunks into a natural-
  language answer is future scope, deliberately out of this module.
  Embeddings here are retrieval infrastructure only.
- **DOCX has no real pagination.** The whole document is extracted as a
  single "page" since the `.docx` format has no fixed page boundaries
  (those are a rendering-time concept, not stored in the file).
- **`token_count` is an approximation** (whitespace word count), not a
  real tokenizer count for any specific embedding model.
- **The pgvector column dimension is fixed at migration time.** Changing
  `EMBEDDING_DIMENSION` to a different value requires a new migration to
  alter the `document_embeddings.embedding` column; existing embeddings at
  the old dimension would need re-embedding.
- Financial calculations (M1-M5) remain entirely deterministic Python and
  are untouched by and unaware of this module.
