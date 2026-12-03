export interface Question {
  prompt: string;
  options: string[];
  correct: number;
  explanation: string;
}

export const glossary: [string, string][] = [
  ["Content hash", "SHA-256 over the tenant ID and the normalized text before redaction. It is the idempotency key."],
  ["Idempotency", "Re-ingesting identical content returns the existing document. Nothing is written twice."],
  ["Chunk", "A bounded slice of redacted text that is embedded and stored as one row in pgvector."],
  ["Chunk overlap", "Characters repeated between neighbouring chunks so a fact across a boundary is not lost."],
  ["Embedding", "A fixed-length numeric vector that places text near similar text in a shared space."],
  ["Cosine similarity", "The angle between two vectors. Here 1.0 means the same direction."],
  ["HNSW index", "A graph index that finds approximate nearest neighbours without scanning every vector."],
  ["Fixture embedder", "A deterministic, offline feature-hash embedding. Reproducible, but not semantic."],
  ["PII redaction", "Replacing emails, SSNs, card numbers and phone numbers with tokens before anything is stored."],
  ["Classification", "A sensitivity label: public, internal, confidential or restricted. Effective values only rise."],
  ["Clearance", "The most sensitive classification a role may ingest, read, search or delete."],
  ["Stage gate", "A cancellation check between pipeline stages. A running stage is not interrupted mid-call."],
  ["Unknown outcome", "The write may or may not have committed. The system never reports it as success."],
  ["Tenant isolation", "Every read and write filters by the tenant from the credential, never from document text."],
];

export const tools: [string, string, string][] = [
  ["FastAPI", "Typed routes, dependency-based authentication and generated OpenAPI with examples.", "API"],
  ["Pydantic v2", "Strict contracts that reject unknown fields, enforce length limits and validate roles.", "Contracts"],
  ["SQLAlchemy 2 + asyncpg", "Async connections and explicit SQL for the pgvector statements.", "Data"],
  ["PostgreSQL + pgvector", "A real vector(384) column with an HNSW cosine index, in the same transactional store.", "Storage"],
  ["Azure OpenAI embeddings", "Production embedding model behind an adapter, requested at 384 dimensions.", "Model"],
  ["httpx", "Explicit timeouts and bounded retries for the embedding REST call.", "Resilience"],
  ["azure-identity", "Managed identity for Azure deployments, so no key is committed.", "Security"],
  ["OpenTelemetry + Prometheus", "Spans per stage and per-stage duration histograms.", "Observability"],
  ["React 19 + Vite + TypeScript", "The stage progress view, API Explorer and learning UI.", "UI"],
  ["Vitest + Playwright", "Unit tests for logic and quiz state, plus browser screenshots and an end-to-end check.", "Testing"],
  ["nginx", "Serves the static UI and proxies /api to the backend inside Compose.", "Edge"],
  ["LangGraph / LangChain", "Deliberately not used. A linear, deterministic pipeline gains nothing from a graph runtime.", "Not used"],
];

export const quizzes: Record<string, Question[]> = {
  "About this Project": [
    { prompt: "Which stage runs first in the ingestion pipeline?", options: ["Embed", "Load", "Store", "Chunk"], correct: 1, explanation: "Load checks size, NUL bytes, UTF-8 and the filename extension before any parsing or model call." },
    { prompt: "What dimension does the embedding column use?", options: ["256", "384", "768", "1536"], correct: 1, explanation: "chunks_v1.embedding is vector(384). Both adapters request 384 dimensions." },
    { prompt: "Which index type accelerates embedding search?", options: ["IVFFlat", "HNSW with cosine operators", "B-tree", "GIN"], correct: 1, explanation: "The migration creates an HNSW index using vector_cosine_ops. The search query orders by the <=> operator." },
    { prompt: "Where does a new document's tenant come from?", options: ["The document text", "The model output", "The API key's principal", "The filename"], correct: 2, explanation: "Tenant is bound to the credential. A body tenant that differs is rejected with IDENTITY_MISMATCH." },
    { prompt: "What does fixture mode mean in this project?", options: ["Live Azure calls with cached answers", "Deterministic offline embeddings with no paid calls", "Random vectors for load tests", "Ingestion disabled"], correct: 1, explanation: "MODEL_PROVIDER=fixture is the default. It hashes features into 384 buckets, so results are repeatable." },
    { prompt: "What does the animated pipeline view display?", options: ["Only the final chunk count", "Each stage's status, duration and detail from the job record", "The model's reasoning", "Token costs"], correct: 1, explanation: "The backend persists every stage transition. The UI polls the job and renders what was recorded." },
    { prompt: "Which statement describes this project's scope?", options: ["It performs reranking", "It is a vertical slice: ingestion, pgvector storage and tenant-scoped vector search, with no reranking or graph retrieval", "It replaces Azure AI Search", "It uses LangGraph for the ingestion loop"], correct: 1, explanation: "Reranking (P12) and graph knowledge (P14) are separate projects. This slice stops at governed storage and search." },
  ],
  "Pipeline & Idempotency": [
    { prompt: "What makes re-ingestion of the same content idempotent?", options: ["The filename", "The upload time", "A unique (tenant, content hash) constraint", "The chunk count"], correct: 2, explanation: "documents_v1 is unique on (tenant_id, content_hash). Equal content for one tenant maps to one document." },
    { prompt: "What does an identical re-ingestion report?", options: ["created, with duplicate chunks", "unchanged, with chunk and embed stages skipped", "failed with DUPLICATE", "an overwritten document"], correct: 1, explanation: "The duplicate check runs after parse. Chunking and embedding are skipped, so no embedding calls are billed." },
    { prompt: "Why does the store stage use a single transaction?", options: ["To make embeddings faster", "So a failed run never leaves a document with partial chunks", "To lock the whole table", "To allow parse retries"], correct: 1, explanation: "The document row and all of its chunks commit together, or neither does." },
    { prompt: "Two identical uploads race. What happens to the second commit?", options: ["It raises a 500", "ON CONFLICT DO NOTHING reports created=false and writes no rows", "It deletes the first document", "It creates a second document"], correct: 1, explanation: "The loser sees a conflict, returns the existing document ID, and reports unchanged." },
    { prompt: "What does unknown_outcome mean?", options: ["The job failed validation", "COMMIT was sent, or the executor stopped, without a confirmed result", "The job is queued", "The embedding model was unknown"], correct: 1, explanation: "The write may exist. The system never reports it as success; re-submitting the same content reconciles it." },
    { prompt: "Why are embedding retries safe?", options: ["Vectors are stored before a retry", "An embedding depends only on its input, and nothing is stored until the store stage", "The provider never times out", "Retries have no limit"], correct: 1, explanation: "Retries are bounded to two, only for transient statuses, and cannot duplicate stored data." },
    { prompt: "What happens to raw document bytes after a job ends?", options: ["They are kept for audit", "They exist only in task memory and are dropped; only redacted chunks are stored", "They are encrypted in the job row", "They are sent to the model"], correct: 1, explanation: "Data minimization: the job row keeps metadata and stage evidence, not the document text." },
  ],
  "Chunking & Embeddings": [
    { prompt: "Why does the chunker pack paragraphs first?", options: ["It reduces tokens to zero", "It keeps semantic units together when they fit the limit", "It sorts chunks by length", "It removes overlap"], correct: 1, explanation: "A paragraph that fits is kept whole, which preserves meaning better than cutting at fixed offsets." },
    { prompt: "What does the 120-character overlap buy?", options: ["Smaller storage", "A fact across a boundary survives in a neighbour, at the cost of extra storage and embedding calls", "Exact token counts", "Faster cosine search"], correct: 1, explanation: "Overlap is a trade-off: recall at a boundary improves, while duplicated text costs storage and compute." },
    { prompt: "What does a character limit ignore?", options: ["Whitespace", "Model tokens, so a chunk is not a token budget", "Unicode", "Overlap"], correct: 1, explanation: "Characters are model-agnostic. Token counts vary by model, so this limit is a conservative proxy." },
    { prompt: "Why are units sized below max minus overlap?", options: ["Tokenizer limits", "So the carried overlap tail plus the next unit always fits in one chunk", "Azure requires it", "It speeds up HNSW"], correct: 1, explanation: "The unit limit is max - overlap - 1, so the seeded chunk never exceeds max_chars." },
    { prompt: "What does the fixture embedder compute?", options: ["A call to Azure with a mock key", "Signed SHA-256 feature hashes of unigrams and bigrams into 384 buckets, normalized", "Python's built-in hash() values", "All zeros"], correct: 1, explanation: "This is deterministic and offline. It captures lexical overlap, not meaning." },
    { prompt: "Why must the fixture avoid Python's built-in hash()?", options: ["It is slower", "It is randomized per process, so vectors would change between runs", "It is not 384 bits", "It is deprecated"], correct: 1, explanation: "Stable hashing is needed so tests, demos and stored vectors agree across restarts." },
    { prompt: "What is a known HNSW trade-off with filtered search?", options: ["It cannot index vectors", "A filter applied after approximate search can return fewer than top_k rows, so recall must be measured", "It ignores ORDER BY", "It needs a restart"], correct: 1, explanation: "This project filters by tenant and clearance. The README documents the recall caveat and the check." },
  ],
  "PII & Access Control": [
    { prompt: "Where is PII redacted?", options: ["Only in the UI", "In the parse stage, before chunks, vectors or previews exist", "After embedding", "It is never redacted"], correct: 1, explanation: "Redaction happens before anything is derived from the text, so raw personal data is not stored." },
    { prompt: "What classification floor does an email address impose?", options: ["public", "internal", "confidential", "restricted"], correct: 2, explanation: "Email raises the effective classification to confidential. SSNs and card numbers raise it to restricted." },
    { prompt: "Why is the content hash keyed with the tenant?", options: ["For speed", "Equal content in two tenants cannot be linked by comparing hashes across tenants", "To avoid hash collisions", "Only for GDPR"], correct: 1, explanation: "The tenant is mixed into the digest, so the hash is not a cross-tenant oracle for content." },
    { prompt: "What is the clearance of the reader role?", options: ["public", "internal", "confidential", "restricted"], correct: 1, explanation: "Readers can search and see internal and public content. Contributors reach confidential, stewards restricted." },
    { prompt: "A reader asks for a confidential document by ID. What should the API return?", options: ["403 with the title", "404 DOCUMENT_NOT_FOUND, so existence is not disclosed", "200 with redacted text", "500"], correct: 1, explanation: "Hiding existence prevents enumeration of sensitive document IDs." },
    { prompt: "Which card-like digit runs are redacted?", options: ["Every 16-digit string", "Digit runs that pass the Luhn check", "Only Visa numbers", "None; cards are not personal data"], correct: 1, explanation: "The Luhn check removes most false positives, such as order numbers, from redaction." },
    { prompt: "Why must the tenant come from the credential, not the request body?", options: ["The body is too large", "Untrusted input, including model output, must never select the tenant; a mismatched body is rejected", "Pydantic requires it", "It saves bytes"], correct: 1, explanation: "Authorization is enforced at the final data access point, using the principal." },
  ],
};
