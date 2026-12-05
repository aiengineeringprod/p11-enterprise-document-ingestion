# P11 / Enterprise Document Ingestion

A standalone learning project: load, parse, chunk, embed and store governed
documents in PostgreSQL with pgvector, then search them with tenant and
clearance filters. Python 3.11 / FastAPI, React 19 / TypeScript, PostgreSQL 16
with pgvector. Azure OpenAI embeddings sit behind an adapter, and an offline
deterministic fixture is the default.

**Implementation:** P11 only. Other PRDs remain separate projects.
**Status:** fresh Docker Compose configuration, image builds, backend and UI
tests, readiness, HTTP and browser checks are recorded in the
[portfolio registry](../project-status.json). The campaign also fixes a
navigation-icon startup crash and adds a render regression test.
Live Azure was not called. Earlier native results remain historical
[verification evidence](docs/verification.md).

## Run with Docker Compose

Docker Desktop or Docker Engine with Compose v2 is required. From this directory:

```sh
# Generate local-only configuration. Never commit .env; do not overwrite an existing one.
umask 077
test ! -e .env && printf 'P11_API_KEY=%s\nPOSTGRES_PASSWORD=%s\nMODEL_PROVIDER=fixture\n' \
  "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env

docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:5211/health/ready
```

Open **http://127.0.0.1:5211**. Paste your `P11_API_KEY` from `.env` into the
connection form. The key stays in memory in the browser.

- **UI:** http://127.0.0.1:5211
- **Swagger:** http://127.0.0.1:5211/docs
- **ReDoc:** http://127.0.0.1:5211/redoc
- **OpenAPI:** http://127.0.0.1:5211/openapi.json (committed copy: [api/openapi.json](api/openapi.json))
- **Jaeger traces:** http://127.0.0.1:16711, service `p11-document-ingestion`
- **Prometheus:** http://127.0.0.1:5211/metrics, steward key required

Only the UI and the trace viewer publish loopback ports. The API and PostgreSQL
are internal to Compose. PostgreSQL data persists in a named volume. Stop with
`docker compose stop`.

## Screenshots

| Ingest Lab | Documents |
|---|---|
| [![Ingest Lab with a completed pipeline](docs/screenshots/ingest-lab.png)](docs/screenshots/ingest-lab.png) | [![Documents with chunk previews](docs/screenshots/documents.png)](docs/screenshots/documents.png) |
| Semantic Search | Knowledge Base |
| [![Semantic search results](docs/screenshots/semantic-search.png)](docs/screenshots/semantic-search.png) | [![About this project](docs/screenshots/knowledge-base.png)](docs/screenshots/knowledge-base.png) |
| API Explorer | Check My Understanding |
| [![API Explorer with Swagger](docs/screenshots/api-explorer.png)](docs/screenshots/api-explorer.png) | [![Quiz tracks](docs/screenshots/understanding.png)](docs/screenshots/understanding.png) |

Mobile layout: [docs/screenshots/mobile.png](docs/screenshots/mobile.png).
Captured by the Playwright test against the running application, with fixture embeddings.

## Try it

1. **Ingest Lab:** keep the defaults, paste some policy text and press **Start ingestion**.
   Watch five stages run in order, each with its own duration and detail.
2. Submit the **same text again.** The outcome is *unchanged*: chunk and embed are
   skipped, and nothing is written twice.
3. Switch to **Upload file** and choose a `.html` file containing an email address.
   The stage detail shows the email redacted and the classification raised to
   *confidential*. Script tags are removed.
4. **Documents:** select a document to see its redacted chunk previews and chunk count.
5. **Semantic Search:** ask a question. Hits are limited to your tenant and clearance.
   Set the key's role to `reader` in `AUTH_KEYS` and restart to see clearance limits.

## Pipeline in brief

| Stage | What it guarantees |
|---|---|
| Load | Allowed types only (`.txt`, `.md`, `.markdown`, `.html`, `.htm`); 512 KB limit; no NUL bytes; UTF-8 only; the filename is reduced to a safe leaf name. |
| Parse | Strips markup and scripts, normalizes text, redacts emails, SSNs, Luhn-valid card numbers and phone numbers, and sets an effective classification. Computes a tenant-keyed SHA-256. |
| Chunk | Paragraph-first, at most 800 characters, 120-character overlap, word-aligned. |
| Embed | Azure OpenAI embeddings at 384 dimensions, or the deterministic fixture. Bounded retries on transient errors only. |
| Store | One transaction: document and chunks. Idempotent on `(tenant, content hash)`. |

Architecture, state machine and trade-offs: [docs/architecture.md](docs/architecture.md).
Design decisions: [ADR 0001](docs/ADR/0001-pgvector-hnsw-explicit-sql.md),
[ADR 0002](docs/ADR/0002-content-hash-idempotency-and-redaction.md).

## API guide

Every route except health requires `X-API-Key`. The key maps to a tenant, a caller
and a role. Roles: **reader** (search, up to internal), **contributor** (ingest
and search, up to confidential), **steward** (also restricted content and metrics).

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live`, `/health/ready` | Liveness; readiness checks the database and the pgvector extension |
| GET | `/api/v1/session` | Identity, role, clearance, embedding model and dimension |
| POST | `/api/v1/documents` | Paste text; 202 with a job, or 200 on an `Idempotency-Key` replay |
| POST | `/api/v1/documents/upload` | Multipart upload of one file |
| GET | `/api/v1/ingestions`, `/api/v1/ingestions/{id}` | Job status with per-stage evidence |
| POST | `/api/v1/ingestions/{id}/cancel` | Cancel at the next stage gate |
| GET | `/api/v1/documents`, `/api/v1/documents/{id}` | Documents with chunk counts; chunk previews |
| DELETE | `/api/v1/documents/{id}` | Delete a document and its chunks |
| POST | `/api/v1/search` | Vector search over the tenant and clearance |
| GET | `/api/v1/code/{module}` | Allowlisted source for the Code Explained page |
| GET | `/metrics` | Steward-only Prometheus metrics |

```sh
curl --fail-with-body http://127.0.0.1:5211/api/v1/documents \
  -H "X-API-Key: $P11_API_KEY" \
  -H "Idempotency-Key: $(openssl rand -hex 16)" \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":"learning-lab","caller_id":"local-engineer",
       "purpose":"Load the leave policy","classification":"internal",
       "filename":"leave-policy.md",
       "text":"Employees accrue 1.5 days of annual leave per month."}'
```

Errors use `{"error":{"code","message"},"request_id"}`. Common codes: 401
`AUTHENTICATION_REQUIRED`, 403 `ROLE_REQUIRED`, `CLASSIFICATION_NOT_PERMITTED`,
`IDENTITY_MISMATCH`; 404 `INGESTION_NOT_FOUND`, `DOCUMENT_NOT_FOUND`; 409
`IDEMPOTENCY_CONFLICT`, `JOB_TERMINAL`; 413 `DOCUMENT_TOO_LARGE`; 422
`VALIDATION_FAILED`, `UNSUPPORTED_FILE_TYPE`; 429 `CAPACITY_EXHAUSTED`; 503
`DATABASE_UNAVAILABLE`, `DEPENDENCY_UNAVAILABLE`.

## Tests

```sh
docker compose --profile test run --rm tests        # backend: pytest, including pgvector integration
docker compose --profile test run --rm ui-tests     # frontend: Vitest
```

Backend tests use a separate ephemeral `p11_test` database, never the application
database. The browser test needs a running stack and the API key:

```sh
cd frontend && npm ci
node node_modules/@playwright/test/cli.js install chromium
P11_API_KEY="$(grep '^P11_API_KEY=' ../.env | cut -d= -f2)" \
  node node_modules/@playwright/test/cli.js test
```

Native runs need PostgreSQL with pgvector and `TEST_DATABASE_URL=postgresql+asyncpg://.../p11_test`.
Vitest and `npx` do not work when the workspace path contains `:`. Use a colon-free copy, or the
Compose profiles. Check the **Not verified** list in [docs/verification.md](docs/verification.md).

## Azure and model mode

Fixture mode is the default and makes no network calls. For Azure embeddings set
`MODEL_PROVIDER=azure`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_EMBEDDING_DEPLOYMENT`
and optionally `AZURE_OPENAI_API_KEY` (omit it to use managed identity), then:

```sh
docker compose up --build -d --force-recreate api
```

The adapter requests 384 dimensions, so the deployment must support the
`dimensions` parameter (for example `text-embedding-3-small`). Live Azure was **not**
verified. Deployment template and steps: [deploy/azure/README.md](deploy/azure/README.md).

## Security and privacy

- **Authentication and scope.** Keys are compared in constant time. Tenant and role
  come only from the credential, never from document text or model output.
- **Clearance.** Each role has a maximum classification for ingest, read, search and
  delete. Out-of-clearance documents return 404, so their existence is hidden.
- **Untrusted content.** Documents are data. Prompt-like text is stored and returned
  as text. Active HTML is stripped. Filenames are reduced to a safe leaf name.
- **Data minimization.** Raw text is discarded after the job. PII is redacted before
  storage. Logs record error types and codes, not document content.
- **Residual risks.** Pattern-based PII redaction misses unusual formats. The API key
  is a shared local secret, not identity-aware ingress. Filtered HNSW recall is
  approximate. There is no malware scanning, OCR or document-level ACL sync.

Threat coverage is limited to the adversarial tests in `backend/tests/test_adversarial.py`.

## Troubleshooting

- **401 on every call.** The key in the connection form must equal `P11_API_KEY` in `.env`.
  Recreate the API after changing `.env`: `docker compose up -d --force-recreate api`.
- **`503 VECTOR_EXTENSION_MISSING` or readiness 503.** The database is not reachable or
  pgvector is missing. Use the `pgvector/pgvector:pg16` image, and check `docker compose logs db`.
- **Job shows `unknown_outcome`.** The write may or may not exist. Re-submit the same
  content; the idempotent store reconciles it. `EXECUTOR_RESTARTED` means the API stopped
  while the job was active.
- **Job shows `timed_out`.** The 30 second job deadline passed before store. Check embedding
  latency and retry limits in `backend/app/config.py`.
- **`CAPACITY_EXHAUSTED`.** Four jobs are active per process. Wait and retry.
- **Port 5211 in use.** Another process is bound to it. Stop it, or change the `ui` port mapping.
- **Docker hangs.** Restart Docker Desktop from its own interface. This template does not
  restart it for you.
- **Vitest finds no tests.** The workspace path contains `:`. Use a colon-free copy.

## Limitations and deferred production controls

- Single API replica. Job tasks run in-process, and restart reconciliation marks them
  `unknown_outcome`. There is no distributed queue.
- Fixture embeddings are lexical, not semantic. Retrieval quality has not been measured.
- No reranking or hybrid retrieval (P12), graph knowledge (P14), or access-control sync
  from source systems.
- No OCR, binary formats (PDF, DOCX), or antivirus scanning.
- No enterprise OIDC, row-level security in PostgreSQL, audit retention automation,
  or key rotation. Retention is by explicit delete only.
- Cancellation is checked between stages. A running embedding call is not interrupted.
- This is a teaching implementation, not a certified production system.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
This reference project also runs Playwright scenarios; install frontend dependencies and Chromium before running locally.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p11 --browser
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
