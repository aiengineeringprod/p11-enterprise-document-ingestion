"""Engine construction and schema. Vector DDL is explicit SQL, not generated ORM metadata."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# Each statement runs separately (asyncpg rejects multi-statement prepared SQL).
SCHEMA_STATEMENTS: tuple[str, ...] = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE IF NOT EXISTS documents_v1 (
      id uuid PRIMARY KEY,
      tenant_id varchar(80) NOT NULL,
      caller_id varchar(80) NOT NULL,
      filename varchar(255) NOT NULL,
      content_hash char(64) NOT NULL,
      classification varchar(16) NOT NULL
        CHECK (classification IN ('public','internal','confidential','restricted')),
      pii_kinds text[] NOT NULL DEFAULT '{}',
      chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
      embedding_model varchar(80) NOT NULL,
      created_at timestamptz NOT NULL,
      updated_at timestamptz NOT NULL,
      CONSTRAINT uq_document_tenant_hash UNIQUE (tenant_id, content_hash)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chunks_v1 (
      id bigserial PRIMARY KEY,
      document_id uuid NOT NULL REFERENCES documents_v1(id) ON DELETE CASCADE,
      tenant_id varchar(80) NOT NULL,
      chunk_index integer NOT NULL CHECK (chunk_index >= 0),
      classification varchar(16) NOT NULL
        CHECK (classification IN ('public','internal','confidential','restricted')),
      pii_kinds text[] NOT NULL DEFAULT '{}',
      content text NOT NULL,
      content_hash char(64) NOT NULL,
      embedding vector(384) NOT NULL,
      embedding_model varchar(80) NOT NULL,
      CONSTRAINT uq_chunk_position UNIQUE (document_id, chunk_index)
    )
    """,
    "CREATE INDEX IF NOT EXISTS chunks_tenant_class_idx ON chunks_v1 (tenant_id, classification)",
    "CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks_v1 "
    "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
    """
    CREATE TABLE IF NOT EXISTS ingestion_jobs_v1 (
      id uuid PRIMARY KEY,
      tenant_id varchar(80) NOT NULL,
      caller_id varchar(80) NOT NULL,
      purpose varchar(200) NOT NULL,
      filename varchar(255) NOT NULL,
      classification varchar(16) NOT NULL,
      status varchar(32) NOT NULL,
      outcome varchar(16),
      idempotency_key varchar(128),
      fingerprint char(64) NOT NULL,
      content_hash char(64),
      document_id uuid,
      chunk_count integer NOT NULL DEFAULT 0,
      pii_kinds text[] NOT NULL DEFAULT '{}',
      error_code varchar(64),
      stages jsonb NOT NULL,
      cancel_requested boolean NOT NULL DEFAULT false,
      trace_id char(32) NOT NULL,
      request_id varchar(64),
      created_at timestamptz NOT NULL,
      updated_at timestamptz NOT NULL,
      CONSTRAINT uq_job_idempotency UNIQUE (tenant_id, idempotency_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ingestion_jobs_status_idx ON ingestion_jobs_v1 (status)",
)


def create_engine_for(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={"timeout": 5, "command_timeout": 10},
    )


async def initialize_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for statement in SCHEMA_STATEMENTS:
            await connection.execute(text(statement))


async def vector_extension_ready(engine: AsyncEngine) -> bool:
    async with engine.connect() as connection:
        found = await connection.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
    return found is not None
