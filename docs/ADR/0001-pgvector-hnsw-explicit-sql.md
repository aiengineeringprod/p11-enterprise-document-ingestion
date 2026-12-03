# ADR 0001: pgvector with an HNSW index and explicit SQL

Status: accepted for P11.

## Context
Embeddings must live next to tenant and classification metadata, be written in
the same transaction as their document, and be searched with an index rather
than a Python scan.

## Decision
- Store vectors in PostgreSQL 16+ with pgvector as `vector(384)`.
- Create an HNSW index with `vector_cosine_ops` and order queries by `<=>`.
- Write and read with explicit SQL through SQLAlchemy `text()`, not an ORM vector type.
  The statements are short and reviewable, and the index use is asserted by a test
  (`EXPLAIN` with sequential scans disabled).

## Consequences
- The dimension is fixed in the schema. Changing the embedding model means a
  migration and a re-embed.
- Filtered HNSW search is approximate. The trade-off is documented in `docs/architecture.md`.
- No extra Python dependency for vectors.
