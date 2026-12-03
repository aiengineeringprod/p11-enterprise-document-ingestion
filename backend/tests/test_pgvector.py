"""Integration tests against a real PostgreSQL with the pgvector extension (TEST_DATABASE_URL)."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db import create_engine_for, initialize_schema
from app.ingestion.embed import FixtureEmbedder, hash_embed
from app.ingestion.store import ChunkRecord, DatabaseUnavailable, VectorStore


@pytest.fixture
async def store():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url or not url.rsplit("/", 1)[-1].startswith("p11_test"):
        pytest.fail("Set TEST_DATABASE_URL to an isolated PostgreSQL database named p11_test*")
    engine = create_engine_for(url)
    await initialize_schema(engine)
    yield VectorStore(engine, embedding_model="fixture-feature-hash-384")
    await engine.dispose()


def record(index, body, classification="internal"):
    return ChunkRecord(
        index=index,
        text=body,
        content_hash=f"{index:064d}",
        classification=classification,
        pii_kinds=[],
        vector=hash_embed(body),
    )


async def test_embedding_column_is_a_real_vector_of_384_with_hnsw_index(store):
    async with store.engine.connect() as connection:
        column = await connection.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'chunks_v1'::regclass AND attname = 'embedding'"
            )
        )
        index = await connection.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunks_embedding_hnsw'")
        )
    assert column == "vector(384)"
    assert "USING hnsw" in index and "vector_cosine_ops" in index


async def test_search_plan_uses_the_hnsw_index_not_a_scan(store):
    plan = await store.explain_search(hash_embed("leave policy"), top_k=3)
    assert "chunks_embedding_hnsw" in plan


async def test_commit_is_idempotent_on_tenant_and_content_hash(store):
    tenant, digest = f"pg-{uuid4()}", "a" * 64
    kwargs = dict(
        tenant_id=tenant,
        caller_id="engineer",
        filename="a.md",
        content_hash=digest,
        classification="internal",
        pii_kinds=[],
        chunks=[record(0, "first chunk body")],
    )
    first_id, created = await store.commit(**kwargs)
    second_id, created_again = await store.commit(**kwargs)
    assert created is True and created_again is False and first_id == second_id
    async with store.engine.connect() as connection:
        chunks = await connection.scalar(
            text("SELECT count(*) FROM chunks_v1 WHERE document_id = :id"), {"id": first_id}
        )
    assert chunks == 1


async def test_failed_write_leaves_no_partial_document(store):
    tenant = f"pg-{uuid4()}"
    bad = ChunkRecord(
        index=0,
        text="wrong dimension",
        content_hash="b" * 64,
        classification="internal",
        pii_kinds=[],
        vector=[0.1, 0.2, 0.3],
    )
    with pytest.raises(DatabaseUnavailable):
        await store.commit(
            tenant_id=tenant,
            caller_id="engineer",
            filename="bad.md",
            content_hash="c" * 64,
            classification="internal",
            pii_kinds=[],
            chunks=[bad],
        )
    assert await store.find_ready(tenant, "c" * 64) is None


async def test_nearest_neighbour_returns_the_exact_text_first(store):
    tenant = f"pg-{uuid4()}"
    bodies = [
        "annual leave accrues monthly",
        "expense claims need receipts",
        "data retention is seven years",
    ]
    await store.commit(
        tenant_id=tenant,
        caller_id="engineer",
        filename="mix.md",
        content_hash="d" * 64,
        classification="internal",
        pii_kinds=[],
        chunks=[record(i, body) for i, body in enumerate(bodies)],
    )
    hits = await store.search(tenant, hash_embed(bodies[1]), ["public", "internal"], top_k=3)
    assert hits[0]["chunk_index"] == 1
    assert hits[0]["score"] > 0.99
    assert hits[0]["score"] >= hits[1]["score"] >= hits[2]["score"]


async def test_search_filters_by_tenant_and_clearance(store):
    tenant, other = f"pg-{uuid4()}", f"pg-{uuid4()}"
    await store.commit(
        tenant_id=tenant,
        caller_id="engineer",
        filename="secret.md",
        content_hash="e" * 64,
        classification="restricted",
        pii_kinds=[],
        chunks=[record(0, "payroll bands for executives", "restricted")],
    )
    vector = hash_embed("payroll bands for executives")
    assert await store.search(tenant, vector, ["public", "internal"], top_k=5) == []
    assert (
        await store.search(
            other, vector, ["public", "internal", "confidential", "restricted"], top_k=5
        )
        == []
    )
    assert len(await store.search(tenant, vector, ["restricted"], top_k=5)) == 1


async def test_fixture_embedder_matches_store_dimension(store):
    vectors = await FixtureEmbedder().embed(["dimension check"])
    assert len(vectors[0]) == 384
