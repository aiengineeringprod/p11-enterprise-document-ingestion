# Architecture

## Request and job flow

```text
Browser / API client
   |  X-API-Key (tenant, caller, role bound to the credential)
   v
FastAPI (main.py) --- auth, identity, role, clearance checks, OpenAPI
   |
   +--> JobRunner (jobs.py) --- persists job row, idempotency key, capacity, deadline
            |
            v  asyncio task, one per job, bytes held in memory only
        IngestionPipeline (ingestion/pipeline.py)
            load  -> parse  -> [dedupe gate] -> chunk -> embed -> store
            load.py  parse.py   (existing hash?)  chunk.py  embed.py  store.py
                                  |  yes: chunk+embed skipped, outcome=unchanged
                                  v
                       PostgreSQL 18 / pgvector (documents_v1, chunks_v1, ingestion_jobs_v1)
```

Search: the query is embedded by the same adapter, then
`ORDER BY embedding <=> query LIMIT k` runs against the HNSW index with
`tenant_id = :tenant AND classification = ANY(:classes)`.

## Stage contract

| Stage | File | Input | Output | Failure codes |
|---|---|---|---|---|
| load | `ingestion/load.py` | filename, bytes | UTF-8 text, kind | FILENAME_INVALID, UNSUPPORTED_FILE_TYPE, DOCUMENT_TOO_LARGE, BINARY_CONTENT_REJECTED, ENCODING_INVALID, EMPTY_DOCUMENT |
| parse | `ingestion/parse.py` | text, tenant | normalized, redacted text; hash; PII counts; PII classification floor | none (pure) |
| dedupe gate | `ingestion/pipeline.py` | tenant, hash | existing document or continue | CLASSIFICATION_CONFLICT |
| chunk | `ingestion/chunk.py` | redacted text | chunks <= 800 chars, 120-char overlap | EMPTY_DOCUMENT |
| embed | `ingestion/embed.py` | chunk texts | 384-d vectors | DEPENDENCY_TIMEOUT, DEPENDENCY_UNAVAILABLE, EMBEDDING_REJECTED, EMBEDDING_CONTRACT_VIOLATION |
| store | `ingestion/store.py` | document + chunks | one transaction | DATABASE_UNAVAILABLE, DATABASE_OUTCOME_UNKNOWN |

Each stage transition is persisted in the job row (`stages` JSONB), so the
animated UI and the API show the same evidence.

## Data model

- `documents_v1`: unique on `(tenant_id, content_hash)`; `classification`, `pii_kinds`, `chunk_count`, `embedding_model`.
- `chunks_v1`: `document_id` (FK, cascade), `tenant_id`, `classification`, `pii_kinds`,
  redacted `content`, `embedding vector(384)`, unique on `(document_id, chunk_index)`.
  Indexes: `(tenant_id, classification)` and `HNSW (embedding vector_cosine_ops)`.
- `ingestion_jobs_v1`: status, outcome, error code, stages, counts, idempotency key
  unique on `(tenant_id, idempotency_key)`, and a request fingerprint.

Raw document text is not stored. Only redacted chunks and their vectors are kept.

## Job states

```text
queued -> running -> completed (outcome: created | unchanged)
                  -> failed            (stable error code)
                  -> timed_out         (job deadline, before store)
                  -> cancelled         (cancel observed at a stage gate)
                  -> unknown_outcome   (store commit result lost, deadline during commit,
                                        or executor restarted while active)
```

`unknown_outcome` is never reported as success. Re-submitting the same content
reconciles it, because the write is idempotent.

## Authorization model

| Role | Clearance | Ingest | Read / search / delete | Metrics |
|---|---|---|---|---|
| reader | internal | no | up to internal | no |
| contributor | confidential | yes, up to confidential | up to confidential | no |
| steward | restricted | yes | up to restricted | yes |

Tenant comes only from the credential. A body `tenant_id` or `caller_id` that
differs is rejected with `IDENTITY_MISMATCH`. Out-of-clearance documents return
`404`, so their existence is not disclosed.

## Trade-offs

- **Character windows, not tokens.** Model-agnostic and deterministic, but not a
  token budget.
- **Overlap.** Improves boundary recall at the cost of storage and embedding calls.
- **Filtered HNSW.** The tenant and clearance filter is applied after approximate
  search, so a small `top_k` can return fewer rows than requested when filters are
  selective. Measure recall before raising tenant counts (see P12 for hybrid retrieval).
- **Fixture embeddings.** Stable and offline, but lexical rather than semantic.
- **Explicit SQL instead of an ORM vector type.** See ADR 0001.
- **No LangGraph.** A linear pipeline with explicit gates is clearer without a graph runtime.
