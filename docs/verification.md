# Verification evidence

## Committed-checkout reproduction (2026-12-06)

A [fresh local committed clone](../../../quality/clean-checkout-checks/20261206T073952Z-efda9f/p11/results.json)
passed **96 backend, 10 frontend and 1 browser tests**, with zero skips.
Its source matched the recorded release fingerprint; frontend dependencies were
installed from the lockfile without copying local `.env` or dependency directories.
The checkout remained clean after fixture CI. Owned Compose resources and the
temporary checkout were removed. Remote fetching, hosted Actions, cold-cache
rebuilds and live Azure remain unverified.

## Current release-readiness campaign

Fresh Compose and browser checks are tracked in the
[portfolio registry](../../project-status.json), independently of the historical
results below. The campaign uncovered a startup crash: adding "From the Book"
had left the knowledge-navigation icon list one entry short. The missing icon
is corrected, with a render regression test covering the disconnected workspace
and every knowledge-navigation item. evidence

Recorded on 2026-12-03 (macOS, Apple Silicon). Read the **Not verified** section first.

## What was run

| Check | Command | Result |
|---|---|---|
| Backend unit and database tests | `pytest -q` in `backend/`, `TEST_DATABASE_URL` set to a `p11_test` database on PostgreSQL 18.6 with pgvector 0.8.7 | **96 passed** (65 database-free, 31 database-backed incl. pgvector integration). Python 3.14 locally; the image targets 3.11. |
| Frontend type check | `node node_modules/typescript/bin/tsc --noEmit` | passed (direct node call; `npx` fails when the path contains `:`) |
| Frontend unit tests | `vitest run` in a colon-free copy of `frontend/` | **9 passed** (Quiz: 3, pipeline logic: 6). Vitest discovers no files when the path contains `:`. |
| Frontend production build | `vite build` | passed |
| Browser end-to-end and screenshots | Playwright Chromium against the built UI on port 5211, proxied to the API | **1 passed**, 7 screenshots written to `docs/screenshots/` |
| Compose configuration | `docker compose config --quiet` | passed |
| OpenAPI export | `GET /openapi.json` from the running API | `api/openapi.json`: 12 paths, 14 operations |

The browser run and OpenAPI export used the same application code as the
container image, but a **native** process (uvicorn on a separate port, and a
Vite preview server) and a native PostgreSQL. This was the only way to run them
because the Docker Desktop engine did not answer API requests during this session.

## Acceptance criteria (PRD section 12)

| Criterion | Evidence | Status |
|---|---|---|
| Setup and execution work from a clean checkout using documented commands | `compose config --quiet` passes. The native run used the same commands. | **Partly verified.** No clean-checkout `docker compose up` was run. |
| API contracts and configuration are versioned | `info.version` 1.0.0 in `api/openapi.json`; `extra="forbid"` on every request model (`test_contracts.py::test_principal_rejects_unknown_role_and_extra_fields`, `::test_submission_rejects_empty_nul_and_extra_fields`); `test_api.py::test_metrics_are_steward_only_and_openapi_is_documented` checks that every operation has a summary. | verified (native) |
| At least 10 positive, negative and boundary tests | 96 tests. Boundary examples: `test_contracts.py::test_submission_text_length_boundary`, `::test_submission_purpose_boundary_is_five_characters`, `::test_search_top_k_boundaries`; `test_load_parse.py::test_load_size_boundary_accepts_exact_limit_and_rejects_one_more`; `test_chunk.py::test_length_boundary_at_max_chars`; `test_api.py::test_upload_size_boundary_and_binary_content_handling`. | verified (native) |
| Authorization and tenant isolation tests pass | `test_api.py::test_tenant_isolation_for_reads_search_and_delete`, `::test_reader_cannot_ingest_and_identity_must_match_credential`, `::test_contributor_cannot_ingest_above_clearance`, `::test_reader_clearance_hides_confidential_documents_and_search_results`, `::test_delete_requires_writer_and_removes_chunks`, `::test_health_and_authentication_contract`. | verified (native) |
| Timeout, retry and unknown-outcome behaviour is demonstrated | Deadline: `test_api.py::test_deadline_exceeded_is_reported_as_timed_out`. Retry bound and transient-only retries: `test_embed.py::test_azure_adapter_retries_transient_status_then_succeeds`, `::test_azure_adapter_does_not_retry_client_errors`, `::test_azure_adapter_bounds_retries_and_reports_unavailable`. Unknown commit: `test_pipeline.py::test_unknown_commit_outcome_is_reported_as_unknown_not_failed`. Executor restart: `test_api.py::test_unknown_outcome_after_executor_restart_is_never_reported_as_success`. Cancellation and capacity: `test_api.py::test_cancellation_takes_effect_at_the_next_stage_gate`, `::test_capacity_limit_returns_429_while_jobs_are_active`. | verified (native, with an injected slow or failing embedder) |
| Traces and operational metrics are queryable | `test_api.py::test_metrics_are_steward_only_and_openapi_is_documented` confirms `p11_ingestion_jobs` is exported to stewards only. Spans `ingest.load` … `ingest.store` are created in `pipeline.py`, but no test asserts them. The Jaeger UI was not started. | **Partly verified.** Metrics verified. Traces not verified. |
| README includes architecture, local run, test, security and troubleshooting | `README.md` sections, `docs/architecture.md`. | verified by inspection |
| Known limitations and deferred production controls are documented | `README.md` "Limitations", `docs/architecture.md` trade-offs. | verified by inspection |

## Functional requirements and project brief

| Requirement | Evidence |
|---|---|
| Validated request with tenant, caller, purpose, correlation | `test_contracts.py` (purpose boundary, identity); `test_api.py::test_paste_ingests_with_stage_evidence_and_chunk_count`; `X-Request-ID` middleware. |
| Load, parse, chunk, embed, store, one file per stage | `ingestion/load.py`, `parse.py`, `chunk.py`, `embed.py`, `store.py`, orchestrated by `pipeline.py`. Unit tests per stage. |
| Idempotent re-ingestion keyed by content hash | `test_pipeline.py::test_identical_reingestion_is_a_noop_and_skips_chunk_and_embed`; `test_api.py::test_reingesting_identical_content_is_idempotent`; `test_pgvector.py::test_commit_is_idempotent_on_tenant_and_content_hash`. |
| Idempotency-Key replay and conflict | `test_api.py::test_idempotency_key_replays_same_job_and_rejects_changed_payload`. |
| Access metadata stored with each chunk | `test_pgvector.py::test_search_filters_by_tenant_and_clearance`; chunks carry `tenant_id`, `classification`, `pii_kinds`. |
| PII redaction and classification floor | `test_load_parse.py::test_redaction_masks_pii_and_validates_card_numbers_with_luhn`, `::test_pii_raises_the_effective_classification_floor`; `test_pipeline.py::test_pii_escalates_declared_public_content_before_storage`. |
| Hash-based duplicate and cross-tenant behaviour | `test_load_parse.py::test_hash_is_stable_across_line_endings_but_separates_tenants_and_pii_variants`. |
| Real vector column and HNSW index, not a Python scan | `test_pgvector.py::test_embedding_column_is_a_real_vector_of_384_with_hnsw_index`, `::test_search_plan_uses_the_hnsw_index_not_a_scan`. |
| Atomic store (no partial document) | `test_pgvector.py::test_failed_write_leaves_no_partial_document`. |
| Deterministic fixture embedding, 384 dimensions | `test_embed.py::test_fixture_embedding_is_deterministic_unit_length_and_fixed_dimension`, `::test_fixture_ranks_related_text_above_unrelated_text`. |
| Adversarial input (prompt injection, active HTML, traversal, NUL, encoding) | `test_adversarial.py` (all); `test_api.py::test_upload_html_strips_active_content_and_stores_text_only`, `::test_prompt_injection_is_stored_as_inert_data`. |
| Knowledge Base, quiz (4 tracks, 7 questions each), Code Explained allowlist | `Quiz.test.tsx::provides at least four learning tracks...`; `test_api.py::test_code_explained_allowlist_rejects_unlisted_modules`; Playwright checks every track's question count. |
| UI: paste or upload, animated stages, document list with chunk counts | `e2e/project.spec.ts` (paste, upload, stage nodes, Documents page, search); `logic.test.ts`. |

## Not verified

- **Docker Compose stack.** `docker compose up --build -d`, the container health check on `127.0.0.1:5211/health/ready`, the `tests` and `ui-tests` container profiles, and the Jaeger container were **not run**. The Docker Desktop daemon did not respond to `docker info` or `docker ps` during this session.
- **Live Azure OpenAI.** No embedding request was sent to Azure. Fixture mode was used throughout. Retry and error mapping are tested with a mocked HTTP transport only.
- **Azure deployment.** Bicep was not compiled (no Azure CLI or Bicep tooling here). No image was built in ACR.
- **Traces.** No OpenTelemetry trace was exported or inspected.
- **Clean-checkout reproduction.** The project was not cloned to a new location and rebuilt from scratch.
- **Performance.** No latency, throughput or recall benchmark was run. The HNSW recall caveat for filtered search is documented but not measured.
- **Python 3.11.** Tests ran on Python 3.14 locally, not the image's 3.11.
- **Security.** No penetration test. The threat model is limited to the tests listed above.
