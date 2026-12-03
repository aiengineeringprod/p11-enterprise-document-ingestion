"""Pipeline behaviour with an in-memory store: idempotency, conflicts, failure injection."""

import pytest

from app.contracts import Classification, PipelineFailure
from app.ingestion.embed import FixtureEmbedder
from app.ingestion.pipeline import IngestionPipeline, PipelineCancelled, PipelineInput, Progress
from app.ingestion.store import CommitOutcomeUnknown


class MemoryStore:
    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}
        self.commits = 0
        self.fail_commit_with = None

    async def find_ready(self, tenant_id, content_hash):
        return self.rows.get((tenant_id, content_hash))

    async def commit(
        self, *, tenant_id, caller_id, filename, content_hash, classification, pii_kinds, chunks
    ):
        self.commits += 1
        if self.fail_commit_with:
            raise self.fail_commit_with
        key = (tenant_id, content_hash)
        if key in self.rows:
            return self.rows[key]["id"], False
        self.rows[key] = {
            "id": f"doc-{len(self.rows) + 1}",
            "classification": classification,
            "chunk_count": len(chunks),
            "pii_kinds": pii_kinds,
        }
        return self.rows[key]["id"], True


class FailingEmbedder(FixtureEmbedder):
    async def embed(self, texts):
        raise PipelineFailure("DEPENDENCY_UNAVAILABLE", "Embedding endpoint unreachable")


async def never_cancelled():
    return False


def make_item(
    text=b"Annual leave accrues 1.5 days per month.",
    filename="policy.md",
    classification=Classification.INTERNAL,
    tenant="tenant-a",
):
    return PipelineInput(
        tenant_id=tenant,
        caller_id="engineer",
        filename=filename,
        data=text,
        classification=classification,
    )


def run_pipeline(store, item, *, embedder=None, max_bytes=10_000, cancelled=never_cancelled):
    states = []

    async def publish(stages):
        states.append([(s.name, s.status) for s in stages])

    pipeline = IngestionPipeline(
        store=store, embedder=embedder or FixtureEmbedder(), max_bytes=max_bytes
    )
    progress = Progress(publish)
    return pipeline, progress, states, lambda: pipeline.run(item, progress, cancelled)


async def test_first_ingest_creates_and_completes_every_stage():
    store = MemoryStore()
    _, progress, states, run = run_pipeline(store, make_item())
    outcome = await run()
    assert outcome.outcome == "created" and outcome.chunk_count == 1 and store.commits == 1
    assert [s.status for s in progress.stages] == ["completed"] * 5
    assert states[0] == [
        ("load", "running"),
        ("parse", "pending"),
        ("chunk", "pending"),
        ("embed", "pending"),
        ("store", "pending"),
    ]


async def test_identical_reingestion_is_a_noop_and_skips_chunk_and_embed():
    store = MemoryStore()
    first = await run_pipeline(store, make_item())[3]()
    _, progress, _, run = run_pipeline(store, make_item())
    second = await run()
    assert second.outcome == "unchanged" and second.document_id == first.document_id
    assert store.commits == 1  # the second run never reached the store write
    assert [s.status for s in progress.stages] == [
        "completed",
        "completed",
        "skipped",
        "skipped",
        "completed",
    ]


async def test_same_content_with_different_classification_conflicts():
    store = MemoryStore()
    await run_pipeline(store, make_item(classification=Classification.INTERNAL))[3]()
    with pytest.raises(PipelineFailure) as info:
        await run_pipeline(store, make_item(classification=Classification.CONFIDENTIAL))[3]()
    assert info.value.code == "CLASSIFICATION_CONFLICT"


async def test_pii_escalates_declared_public_content_before_storage():
    store = MemoryStore()
    outcome = await run_pipeline(
        store,
        make_item(text=b"Reach ops@example.com for access.", classification=Classification.PUBLIC),
    )[3]()
    assert outcome.classification is Classification.CONFIDENTIAL
    assert outcome.pii_kinds == ["email"]


async def test_embedding_failure_stops_before_any_write():
    store = MemoryStore()
    with pytest.raises(PipelineFailure) as info:
        await run_pipeline(store, make_item(), embedder=FailingEmbedder())[3]()
    assert info.value.code == "DEPENDENCY_UNAVAILABLE" and info.value.status == "failed"
    assert store.commits == 0


async def test_unknown_commit_outcome_is_reported_as_unknown_not_failed():
    store = MemoryStore()
    store.fail_commit_with = CommitOutcomeUnknown("COMMIT result not received")
    with pytest.raises(PipelineFailure) as info:
        await run_pipeline(store, make_item())[3]()
    assert info.value.code == "DATABASE_OUTCOME_UNKNOWN" and info.value.status == "unknown_outcome"


async def test_cancellation_is_checked_before_work_begins():
    async def cancelled():
        return True

    store = MemoryStore()
    with pytest.raises(PipelineCancelled):
        await run_pipeline(store, make_item(), cancelled=cancelled)[3]()
    assert store.commits == 0


async def test_size_limit_rejects_before_parsing():
    store = MemoryStore()
    with pytest.raises(PipelineFailure) as info:
        await run_pipeline(store, make_item(), max_bytes=10)[3]()
    assert info.value.code == "DOCUMENT_TOO_LARGE"


async def test_progress_publishes_each_transition():
    store = MemoryStore()
    _, _, states, run = run_pipeline(store, make_item())
    await run()
    running_stages = [
        next(name for name, status in frame if status == "running")
        for frame in states
        if any(status == "running" for _, status in frame)
    ]
    assert running_stages == ["load", "parse", "chunk", "embed", "store"]
