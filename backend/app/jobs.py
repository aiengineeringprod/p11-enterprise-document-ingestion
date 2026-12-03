"""Ingestion jobs: durable state, idempotent submission, capacity, deadline and cancellation.

A job row is the evidence trail: stage timings, outcome, error code and counts.
The raw document bytes live only in the running task's memory and are discarded
when the job ends.
"""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .contracts import (
    Classification,
    DomainError,
    IngestionJobView,
    PipelineFailure,
    Principal,
    StageView,
)
from .ingestion.pipeline import (
    STAGES,
    IngestionPipeline,
    PipelineCancelled,
    PipelineInput,
    Progress,
    StageState,
)
from .telemetry import jobs_finished

logger = logging.getLogger("p11")
TERMINAL = ("completed", "failed", "timed_out", "cancelled", "unknown_outcome")


def _stage_dicts(stages: list[StageState]) -> list[dict[str, Any]]:
    return [
        {"name": s.name, "status": s.status, "duration_ms": s.duration_ms, "detail": s.detail}
        for s in stages
    ]


def job_view(row: dict) -> IngestionJobView:
    stages = row["stages"]
    if isinstance(stages, str):
        stages = json.loads(stages)
    return IngestionJobView(
        id=str(row["id"]),
        tenant_id=row["tenant_id"],
        caller_id=row["caller_id"],
        purpose=row["purpose"],
        status=row["status"],
        outcome=row["outcome"],
        filename=row["filename"],
        classification=Classification(row["classification"]),
        content_hash=row["content_hash"],
        document_id=str(row["document_id"]) if row["document_id"] else None,
        chunk_count=row["chunk_count"],
        pii_kinds=list(row["pii_kinds"] or []),
        error_code=row["error_code"],
        stages=[StageView(**stage) for stage in stages],
        cancel_requested=row["cancel_requested"],
        trace_id=row["trace_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        evidence_reference=f"/api/v1/ingestions/{row['id']}",
    )


class JobStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def reconcile(self) -> int:
        """Jobs still active at process start were interrupted: never assume success."""
        async with self.engine.begin() as connection:
            result = await connection.execute(
                text(
                    "UPDATE ingestion_jobs_v1 SET status = 'unknown_outcome', "
                    "error_code = 'EXECUTOR_RESTARTED', updated_at = :now "
                    "WHERE status IN ('queued', 'running')"
                ),
                {"now": datetime.now(UTC)},
            )
        return result.rowcount

    async def insert(self, row: dict) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO ingestion_jobs_v1 (id, tenant_id, caller_id, purpose, filename, "
                    "classification, status, idempotency_key, fingerprint, stages, trace_id, request_id, "
                    "created_at, updated_at) VALUES (:id, :tenant, :caller, :purpose, :filename, "
                    ":classification, :status, :key, :fingerprint, CAST(:stages AS jsonb), :trace, "
                    ":request, :now, :now)"
                ),
                {
                    **row,
                    "id": _as_uuid(row["id"]),
                    "stages": json.dumps(row["stages"]),
                    "now": datetime.now(UTC),
                },
            )

    async def get(self, tenant_id: str, job_id: str) -> dict | None:
        async with self.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        text(
                            "SELECT * FROM ingestion_jobs_v1 WHERE tenant_id = :tenant AND id = :id"
                        ),
                        {"tenant": tenant_id, "id": _as_uuid(job_id)},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else dict(row)

    async def by_key(self, tenant_id: str, key: str) -> dict | None:
        async with self.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        text(
                            "SELECT * FROM ingestion_jobs_v1 WHERE tenant_id = :tenant "
                            "AND idempotency_key = :key"
                        ),
                        {"tenant": tenant_id, "key": key},
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else dict(row)

    async def list_recent(self, tenant_id: str) -> list[dict]:
        async with self.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        text(
                            "SELECT * FROM ingestion_jobs_v1 WHERE tenant_id = :tenant "
                            "ORDER BY created_at DESC LIMIT 50"
                        ),
                        {"tenant": tenant_id},
                    )
                )
                .mappings()
                .all()
            )
        return [dict(row) for row in rows]

    async def save_progress(self, job_id: str, stages: list[dict]) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE ingestion_jobs_v1 SET status = 'running', stages = CAST(:stages AS jsonb), "
                    "updated_at = :now WHERE id = :id"
                ),
                {"stages": json.dumps(stages), "now": datetime.now(UTC), "id": _as_uuid(job_id)},
            )

    async def cancel_requested(self, job_id: str) -> bool:
        async with self.engine.connect() as connection:
            value = await connection.scalar(
                text("SELECT cancel_requested FROM ingestion_jobs_v1 WHERE id = :id"),
                {"id": _as_uuid(job_id)},
            )
        return bool(value)

    async def request_cancel(self, tenant_id: str, job_id: str) -> bool:
        async with self.engine.begin() as connection:
            result = await connection.execute(
                text(
                    "UPDATE ingestion_jobs_v1 SET cancel_requested = true, updated_at = :now "
                    "WHERE tenant_id = :tenant AND id = :id AND status IN ('queued', 'running')"
                ),
                {"tenant": tenant_id, "id": _as_uuid(job_id), "now": datetime.now(UTC)},
            )
        return result.rowcount == 1

    async def finish(self, job_id: str, values: dict[str, Any]) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE ingestion_jobs_v1 SET status = :status, outcome = :outcome, "
                    "error_code = :error_code, classification = :classification, "
                    "content_hash = :content_hash, document_id = :document_id, "
                    "chunk_count = :chunk_count, pii_kinds = :pii_kinds, "
                    "stages = CAST(:stages AS jsonb), updated_at = :now WHERE id = :id"
                ),
                {
                    **values,
                    "document_id": _as_uuid(values["document_id"])
                    if values.get("document_id")
                    else None,
                    "stages": json.dumps(values["stages"]),
                    "now": datetime.now(UTC),
                    "id": _as_uuid(job_id),
                },
            )


def _as_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        return UUID(int=0)


class JobRunner:
    def __init__(
        self,
        *,
        jobs: JobStore,
        pipeline: IngestionPipeline,
        max_concurrent: int,
        deadline_seconds: float,
    ) -> None:
        self.jobs = jobs
        self.pipeline = pipeline
        self.max_concurrent = max_concurrent
        self.deadline_seconds = deadline_seconds
        self.tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def submit(
        self,
        principal: Principal,
        *,
        purpose: str,
        classification: Classification,
        item: PipelineInput,
        request_id: str | None,
        idempotency_key: str | None,
    ) -> tuple[dict, bool]:
        content_digest = hashlib.sha256(item.data).hexdigest()
        fingerprint = hashlib.sha256(
            f"{item.filename}\x00{classification.value}\x00{content_digest}".encode()
        ).hexdigest()
        async with self._lock:
            if idempotency_key:
                existing = await self.jobs.by_key(principal.tenant_id, idempotency_key)
                if existing is not None:
                    if existing["fingerprint"] != fingerprint:
                        raise DomainError(
                            409, "IDEMPOTENCY_CONFLICT", "Key was used for a different submission"
                        )
                    return existing, False
            if len(self.tasks) >= self.max_concurrent:
                raise DomainError(
                    429, "CAPACITY_EXHAUSTED", "Ingestion capacity is full; retry later"
                )
            job_id = str(uuid4())
            row = {
                "id": job_id,
                "tenant": principal.tenant_id,
                "caller": principal.caller_id,
                "purpose": purpose,
                "filename": item.filename,
                "classification": classification.value,
                "status": "queued",
                "key": idempotency_key,
                "fingerprint": fingerprint,
                "stages": _stage_dicts([StageState(name) for name in STAGES]),
                "trace": uuid4().hex,
                "request": request_id,
            }
            await self.jobs.insert(row)
            self.tasks[job_id] = asyncio.create_task(self._execute(job_id, item))
        stored = await self.jobs.get(principal.tenant_id, job_id)
        return stored or row, True

    async def _execute(self, job_id: str, item: PipelineInput) -> None:
        async def publish(stages: list[StageState]) -> None:
            await self.jobs.save_progress(job_id, _stage_dicts(stages))

        progress = Progress(publish)
        status: str | None = None
        error_code: str | None = None
        values: dict[str, Any] = {}
        try:
            async with asyncio.timeout(self.deadline_seconds):
                result = await self.pipeline.run(
                    item, progress, lambda: self.jobs.cancel_requested(job_id)
                )
            status = "completed"
            values = {
                "outcome": result.outcome,
                "classification": result.classification.value,
                "content_hash": result.content_hash,
                "document_id": result.document_id,
                "chunk_count": result.chunk_count,
                "pii_kinds": result.pii_kinds,
            }
        except PipelineFailure as failure:
            status, error_code = failure.status, failure.code
            await self._fail_current(progress, failure.message)
        except PipelineCancelled:
            status, error_code = "cancelled", "CANCELLED_BY_CALLER"
            await self._fail_current(progress, "Cancelled before the next stage")
        except TimeoutError:
            if progress.current == "store":
                status, error_code = "unknown_outcome", "DEADLINE_DURING_COMMIT"
            else:
                status, error_code = "timed_out", "DEADLINE_EXCEEDED"
            await self._fail_current(progress, "Stopped at the job deadline")
        except Exception as exc:  # task boundary: log the type only, never content
            logger.error("ingestion_failed job_id=%s type=%s", job_id, type(exc).__name__)
            status, error_code = "failed", "INTERNAL_FAILURE"
            await self._fail_current(progress, "Unexpected failure; see request logs")
        finally:
            if status is None:  # cancelled by shutdown: outcome is unknown
                status, error_code = "unknown_outcome", "EXECUTOR_STOPPED"
            self.tasks.pop(job_id, None)
            jobs_finished.labels(status=status, outcome=values.get("outcome", "none")).inc()
            await self.jobs.finish(
                job_id,
                {
                    "status": status,
                    "outcome": values.get("outcome"),
                    "error_code": error_code,
                    "classification": values.get("classification", item.classification.value),
                    "content_hash": values.get("content_hash"),
                    "document_id": values.get("document_id"),
                    "chunk_count": values.get("chunk_count", 0),
                    "pii_kinds": values.get("pii_kinds", []),
                    "stages": _stage_dicts(progress.stages),
                },
            )
            logger.info("ingestion_finished job_id=%s status=%s", job_id, status)

    async def _fail_current(self, progress: Progress, detail: str) -> None:
        if progress.current:
            await progress.fail(progress.current, detail)

    async def cancel_all(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
