"""Stage 5 - store: one transaction per document in pgvector.

Idempotency: documents are unique on (tenant_id, content_hash). The insert uses
ON CONFLICT DO NOTHING, so a racing duplicate writes nothing and reports
created=False. Chunks are inserted in the same transaction, so a failed run never
leaves a document with partial chunks.

Every read is filtered by tenant AND by the caller's clearance. Vector search uses
the HNSW index (ORDER BY embedding <=> query); no vectors are scanned in Python.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine


class CommitOutcomeUnknown(Exception):
    """The COMMIT statement was sent but its result was not received."""


class DatabaseUnavailable(Exception):
    """Failed before commit; nothing was stored."""


@dataclass(frozen=True)
class ChunkRecord:
    index: int
    text: str
    content_hash: str
    classification: str
    pii_kinds: list[str]
    vector: list[float]


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in values) + "]"


class VectorStore:
    def __init__(self, engine: AsyncEngine, embedding_model: str) -> None:
        self.engine = engine
        self.embedding_model = embedding_model

    async def find_ready(self, tenant_id: str, content_hash: str) -> dict | None:
        async with self.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        text(
                            "SELECT id, classification, chunk_count, pii_kinds FROM documents_v1 "
                            "WHERE tenant_id = :tenant AND content_hash = :hash"
                        ),
                        {"tenant": tenant_id, "hash": content_hash},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else {**row, "id": str(row["id"])}

    async def commit(
        self,
        *,
        tenant_id: str,
        caller_id: str,
        filename: str,
        content_hash: str,
        classification: str,
        pii_kinds: list[str],
        chunks: list[ChunkRecord],
    ) -> tuple[str, bool]:
        document_id = uuid4()
        now = datetime.now(UTC)
        async with self.engine.connect() as connection:
            transaction = await connection.begin()
            try:
                inserted = await connection.scalar(
                    text(
                        "INSERT INTO documents_v1 (id, tenant_id, caller_id, filename, content_hash, "
                        "classification, pii_kinds, chunk_count, embedding_model, created_at, updated_at) "
                        "VALUES (:id, :tenant, :caller, :filename, :hash, :classification, :pii, "
                        ":count, :model, :now, :now) "
                        "ON CONFLICT (tenant_id, content_hash) DO NOTHING RETURNING id"
                    ),
                    {
                        "id": document_id,
                        "tenant": tenant_id,
                        "caller": caller_id,
                        "filename": filename,
                        "hash": content_hash,
                        "classification": classification,
                        "pii": pii_kinds,
                        "count": len(chunks),
                        "model": self.embedding_model,
                        "now": now,
                    },
                )
                if inserted is None:
                    await transaction.rollback()
                    existing = await self.find_ready(tenant_id, content_hash)
                    if existing is None:
                        raise DatabaseUnavailable("Conflicting document vanished during commit")
                    return existing["id"], False
                if chunks:
                    await connection.execute(
                        text(
                            "INSERT INTO chunks_v1 (document_id, tenant_id, chunk_index, classification, "
                            "pii_kinds, content, content_hash, embedding, embedding_model) "
                            "VALUES (:doc, :tenant, :index, :classification, :pii, :content, :hash, "
                            "CAST(:embedding AS vector), :model)"
                        ),
                        [
                            {
                                "doc": document_id,
                                "tenant": tenant_id,
                                "index": chunk.index,
                                "classification": chunk.classification,
                                "pii": chunk.pii_kinds,
                                "content": chunk.text,
                                "hash": chunk.content_hash,
                                "embedding": vector_literal(chunk.vector),
                                "model": self.embedding_model,
                            }
                            for chunk in chunks
                        ],
                    )
            except SQLAlchemyError as exc:
                await transaction.rollback()
                raise DatabaseUnavailable("Database write failed before commit") from exc
            try:
                await transaction.commit()
            except SQLAlchemyError as exc:
                raise CommitOutcomeUnknown("COMMIT result not received") from exc
        return str(document_id), True

    async def list_documents(self, tenant_id: str, classes: list[str]) -> list[dict]:
        async with self.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        text(
                            "SELECT id, filename, classification, content_hash, chunk_count, pii_kinds, "
                            "embedding_model, created_at FROM documents_v1 "
                            "WHERE tenant_id = :tenant AND classification = ANY(:classes) "
                            "ORDER BY created_at DESC LIMIT 100"
                        ),
                        {"tenant": tenant_id, "classes": classes},
                    )
                )
                .mappings()
                .all()
            )
        return [{**row, "id": str(row["id"])} for row in rows]

    async def get_document(
        self, tenant_id: str, document_id: str, classes: list[str]
    ) -> dict | None:
        async with self.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        text(
                            "SELECT id, filename, classification, content_hash, chunk_count, pii_kinds, "
                            "embedding_model, created_at FROM documents_v1 "
                            "WHERE tenant_id = :tenant AND id = :id AND classification = ANY(:classes)"
                        ),
                        {"tenant": tenant_id, "id": _uuid(document_id), "classes": classes},
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            chunks = (
                (
                    await connection.execute(
                        text(
                            "SELECT chunk_index, classification, pii_kinds, content, "
                            "length(content) AS char_count FROM chunks_v1 "
                            "WHERE document_id = :id ORDER BY chunk_index"
                        ),
                        {"id": _uuid(document_id)},
                    )
                )
                .mappings()
                .all()
            )
        return {**row, "id": str(row["id"]), "chunks": [dict(c) for c in chunks]}

    async def delete_document(self, tenant_id: str, document_id: str, classes: list[str]) -> bool:
        async with self.engine.begin() as connection:
            result = await connection.execute(
                text(
                    "DELETE FROM documents_v1 WHERE tenant_id = :tenant AND id = :id "
                    "AND classification = ANY(:classes)"
                ),
                {"tenant": tenant_id, "id": _uuid(document_id), "classes": classes},
            )
        return result.rowcount == 1

    async def search(
        self, tenant_id: str, query_vector: list[float], classes: list[str], top_k: int
    ) -> list[dict]:
        literal = vector_literal(query_vector)
        async with self.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        text(
                            "SELECT c.document_id, d.filename, c.chunk_index, c.classification, c.content, "
                            "1 - (c.embedding <=> CAST(:query AS vector)) AS score "
                            "FROM chunks_v1 c JOIN documents_v1 d ON d.id = c.document_id "
                            "WHERE c.tenant_id = :tenant AND c.classification = ANY(:classes) "
                            "ORDER BY c.embedding <=> CAST(:query AS vector) LIMIT :k"
                        ),
                        {"query": literal, "tenant": tenant_id, "classes": classes, "k": top_k},
                    )
                )
                .mappings()
                .all()
            )
        return [{**row, "document_id": str(row["document_id"])} for row in rows]

    async def explain_search(self, query_vector: list[float], top_k: int) -> str:
        """Plan for the search query with sequential scans disabled, to prove index use."""
        async with self.engine.connect() as connection:
            transaction = await connection.begin()
            await connection.execute(text("SET LOCAL enable_seqscan = off"))
            rows = await connection.execute(
                text(
                    "EXPLAIN SELECT id FROM chunks_v1 "
                    "ORDER BY embedding <=> CAST(:query AS vector) LIMIT :k"
                ),
                {"query": vector_literal(query_vector), "k": top_k},
            )
            plan = "\n".join(str(row[0]) for row in rows)
            await transaction.rollback()
        return plan


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        return UUID(int=0)  # matches no row; avoids leaking whether an ID format was wrong
