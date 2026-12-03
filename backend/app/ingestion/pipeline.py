"""Orchestrates load -> parse -> chunk -> embed -> store with stage-level progress.

Stage gates check for cancellation before each stage. A stage that is already
running (for example one embedding request) finishes first, so cancellation has
stage granularity, not instruction granularity.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Protocol

from ..contracts import Classification, PipelineFailure, max_classification
from ..telemetry import stage_seconds, tracer
from .chunk import chunk_text
from .embed import Embedder
from .load import load_document
from .parse import parse_document, pii_kinds_in
from .store import ChunkRecord, CommitOutcomeUnknown, DatabaseUnavailable

STAGES: tuple[str, ...] = ("load", "parse", "chunk", "embed", "store")


class PipelineCancelled(Exception):
    pass


class DocumentStore(Protocol):
    async def find_ready(self, tenant_id: str, content_hash: str) -> dict | None: ...

    async def commit(self, **kwargs) -> tuple[str, bool]: ...


@dataclass
class StageState:
    name: str
    status: str = "pending"
    duration_ms: int | None = None
    detail: str = ""


class Progress:
    """Tracks stage state and publishes every transition for the animated UI."""

    def __init__(self, publish: Callable[[list[StageState]], Awaitable[None]]) -> None:
        self.stages = [StageState(name) for name in STAGES]
        self.current: str | None = None
        self._publish = publish
        self._started = 0.0

    def _stage(self, name: str) -> StageState:
        return next(stage for stage in self.stages if stage.name == name)

    async def begin(self, name: str) -> None:
        self.current = name
        self._stage(name).status = "running"
        self._started = perf_counter()
        await self._publish(self.stages)

    async def finish(self, name: str, detail: str) -> None:
        stage = self._stage(name)
        stage.duration_ms = int((perf_counter() - self._started) * 1000)
        stage.status, stage.detail = "completed", detail
        stage_seconds.labels(stage=name).observe(stage.duration_ms / 1000)
        self.current = None
        await self._publish(self.stages)

    async def skip(self, name: str, detail: str) -> None:
        stage = self._stage(name)
        stage.status, stage.detail = "skipped", detail
        await self._publish(self.stages)

    async def fail(self, name: str, detail: str) -> None:
        stage = self._stage(name)
        stage.duration_ms = int((perf_counter() - self._started) * 1000) if self._started else None
        stage.status, stage.detail = "failed", detail
        self.current = None
        await self._publish(self.stages)


@dataclass(frozen=True)
class PipelineInput:
    tenant_id: str
    caller_id: str
    filename: str
    data: bytes
    classification: Classification


@dataclass(frozen=True)
class PipelineOutcome:
    outcome: str  # created | unchanged
    document_id: str
    content_hash: str
    chunk_count: int
    pii_kinds: list[str] = field(default_factory=list)
    classification: Classification = Classification.INTERNAL


def _pii_summary(counts: dict[str, int]) -> str:
    if not counts:
        return "no PII found"
    return "redacted " + ", ".join(f"{kind} x{count}" for kind, count in sorted(counts.items()))


class IngestionPipeline:
    def __init__(
        self,
        *,
        store: DocumentStore,
        embedder: Embedder,
        max_bytes: int,
        chunk_max_chars: int = 800,
        chunk_overlap_chars: int = 120,
        embed_batch_size: int = 16,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.max_bytes = max_bytes
        self.chunk_max_chars = chunk_max_chars
        self.chunk_overlap_chars = chunk_overlap_chars
        self.embed_batch_size = embed_batch_size

    async def run(
        self,
        item: PipelineInput,
        progress: Progress,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> PipelineOutcome:
        async def gate() -> None:
            if await is_cancelled():
                raise PipelineCancelled()

        await gate()
        await progress.begin("load")
        with tracer.start_as_current_span("ingest.load"):
            loaded = load_document(item.filename, item.data, self.max_bytes)
        await progress.finish("load", f"{len(item.data)} bytes accepted as {loaded.kind}")

        await gate()
        await progress.begin("parse")
        with tracer.start_as_current_span("ingest.parse"):
            parsed = parse_document(loaded, item.tenant_id)
        effective = max_classification(item.classification, parsed.pii_floor)
        await progress.finish(
            "parse",
            f"{len(parsed.text)} normalized chars; {_pii_summary(parsed.pii_counts)}; "
            f"effective classification {effective.value}",
        )

        await gate()
        existing = await self.store.find_ready(item.tenant_id, parsed.content_hash)
        if existing is not None:
            if existing["classification"] != effective.value:
                raise PipelineFailure(
                    "CLASSIFICATION_CONFLICT",
                    "Identical content already ingested with a different classification",
                )
            await progress.skip("chunk", "Already ingested; not re-chunked")
            await progress.skip("embed", "Already ingested; no embedding calls")
            await progress.begin("store")
            await progress.finish(
                "store", "Content hash matched an existing document; nothing written"
            )
            return PipelineOutcome(
                outcome="unchanged",
                document_id=existing["id"],
                content_hash=parsed.content_hash,
                chunk_count=int(existing["chunk_count"]),
                pii_kinds=list(existing["pii_kinds"] or []),
                classification=effective,
            )

        await gate()
        await progress.begin("chunk")
        with tracer.start_as_current_span("ingest.chunk"):
            chunks = chunk_text(parsed.text, self.chunk_max_chars, self.chunk_overlap_chars)
        if not chunks:
            raise PipelineFailure("EMPTY_DOCUMENT", "No text remained after normalization")
        await progress.finish(
            "chunk", f"{len(chunks)} chunks, at most {self.chunk_max_chars} characters each"
        )

        await gate()
        await progress.begin("embed")
        vectors: list[list[float]] = []
        with tracer.start_as_current_span("ingest.embed"):
            for start in range(0, len(chunks), self.embed_batch_size):
                batch = chunks[start : start + self.embed_batch_size]
                vectors.extend(await self.embedder.embed([chunk.text for chunk in batch]))
        if len(vectors) != len(chunks):
            raise PipelineFailure(
                "EMBEDDING_CONTRACT_VIOLATION", "Vector count does not match chunks"
            )
        await progress.finish(
            "embed", f"{len(vectors)} vectors x {self.embedder.dimension} via {self.embedder.name}"
        )

        await gate()
        await progress.begin("store")
        records = [
            ChunkRecord(
                index=chunk.index,
                text=chunk.text,
                content_hash=chunk.content_hash,
                classification=effective.value,
                pii_kinds=pii_kinds_in(chunk.text),
                vector=vector,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        with tracer.start_as_current_span("ingest.store"):
            try:
                document_id, created = await self.store.commit(
                    tenant_id=item.tenant_id,
                    caller_id=item.caller_id,
                    filename=parsed.filename,
                    content_hash=parsed.content_hash,
                    classification=effective.value,
                    pii_kinds=parsed.pii_kinds,
                    chunks=records,
                )
            except CommitOutcomeUnknown as exc:
                raise PipelineFailure(
                    "DATABASE_OUTCOME_UNKNOWN",
                    "Commit result was not received; re-submit the same content to reconcile",
                    status="unknown_outcome",
                ) from exc
            except DatabaseUnavailable as exc:
                raise PipelineFailure(
                    "DATABASE_UNAVAILABLE", "Database unavailable; nothing stored"
                ) from exc
        detail = (
            f"Committed 1 document and {len(chunks)} chunks in one transaction"
            if created
            else "Concurrent duplicate committed first; nothing written"
        )
        await progress.finish("store", detail)
        return PipelineOutcome(
            outcome="created" if created else "unchanged",
            document_id=document_id,
            content_hash=parsed.content_hash,
            chunk_count=len(chunks),
            pii_kinds=parsed.pii_kinds,
            classification=effective,
        )
