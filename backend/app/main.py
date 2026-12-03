"""FastAPI entry point: authentication, roles, clearance, routes and OpenAPI metadata."""

import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, Header, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .contracts import (
    ROLE_CLEARANCE,
    TENANT_PATTERN,
    WRITE_ROLES,
    ChunkPreview,
    Classification,
    DocumentDetail,
    DocumentSubmission,
    DocumentSummary,
    DomainError,
    ErrorResponse,
    IngestionJobView,
    PipelineFailure,
    Principal,
    SearchHit,
    SearchRequest,
    SearchResponse,
    at_most,
    within_clearance,
)
from .db import create_engine_for, initialize_schema, vector_extension_ready
from .ingestion.embed import EMBEDDING_DIMENSION, Embedder
from .ingestion.load import sanitize_filename
from .ingestion.pipeline import IngestionPipeline, PipelineInput
from .ingestion.store import VectorStore
from .jobs import JobRunner, JobStore, job_view
from .providers import build_embedder
from .telemetry import configure_tracing

logger = logging.getLogger("p11")
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)
APP_ROOT = Path(__file__).resolve().parent
# Allowlist for the Code Explained page. Nothing outside this map is readable.
CODE_MODULES: dict[str, str] = {
    "pipeline": "ingestion/pipeline.py",
    "load": "ingestion/load.py",
    "parse": "ingestion/parse.py",
    "chunk": "ingestion/chunk.py",
    "embed": "ingestion/embed.py",
    "store": "ingestion/store.py",
    "jobs": "jobs.py",
    "api": "main.py",
}


def preview(text: str, limit: int = 160) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


Identity = Annotated[Principal, Depends(authenticate)]
OptionalIdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$"),
]


def check_identity(tenant_id: str, caller_id: str, principal: Principal) -> None:
    if tenant_id != principal.tenant_id or caller_id != principal.caller_id:
        raise DomainError(403, "IDENTITY_MISMATCH", "Tenant and caller must match the credential")


def require_writer(principal: Principal) -> None:
    if principal.role not in WRITE_ROLES:
        raise DomainError(403, "ROLE_REQUIRED", "This action requires contributor or steward role")


def classes_for(principal: Principal) -> list[str]:
    return at_most(ROLE_CLEARANCE[principal.role])


def create_app(settings: Settings | None = None, embedder: Embedder | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        engine = create_engine_for(configured.database_url)
        active_embedder = embedder or build_embedder(configured)
        vectors = VectorStore(engine, embedding_model=active_embedder.name)
        jobs = JobStore(engine)
        pipeline = IngestionPipeline(
            store=vectors,
            embedder=active_embedder,
            max_bytes=configured.max_document_bytes,
            chunk_max_chars=configured.chunk_max_chars,
            chunk_overlap_chars=configured.chunk_overlap_chars,
        )
        app.state.settings = configured
        app.state.engine = engine
        app.state.embedder = active_embedder
        app.state.vectors = vectors
        app.state.jobs = jobs
        app.state.runner = JobRunner(
            jobs=jobs,
            pipeline=pipeline,
            max_concurrent=configured.max_concurrent_jobs,
            deadline_seconds=configured.job_deadline_seconds,
        )
        tracing = configure_tracing()
        try:
            await initialize_schema(engine)
            await jobs.reconcile()
            yield
        finally:
            await app.state.runner.cancel_all()
            await engine.dispose()
            if hasattr(active_embedder, "aclose"):
                await active_embedder.aclose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P11 | Enterprise Document Ingestion",
        version="1.0.0",
        description=(
            "Load, parse, chunk, embed and store governed documents in pgvector. Re-ingesting "
            "identical content is a no-op keyed by a tenant-scoped content hash. Every request "
            "requires X-API-Key; tenant, caller and role come from the credential. Clearance "
            "limits which classifications a caller can ingest, read, search or delete. Ingestion "
            "is asynchronous: POST returns 202 with a job; poll the job for stage progress. "
            "PII is redacted before storage, and raw document text is not retained."
        ),
        lifespan=lifespan,
        responses={
            code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 413, 422, 429, 503)
        },
        swagger_ui_parameters={"persistAuthorization": False},
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request values: they can contain personal data.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        logger.warning("validation_rejected request_id=%s", request.state.request_id)
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error(
            "request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": "1.0.0"}

    @app.get("/health/ready", tags=["Operations"], summary="Database and pgvector readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            if not await vector_extension_ready(request.app.state.engine):
                raise DomainError(
                    503, "VECTOR_EXTENSION_MISSING", "pgvector extension is not installed"
                )
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get(
        "/api/v1/session",
        tags=["Session"],
        summary="Authenticated identity, clearance and model mode",
    )
    async def session(request: Request, principal: Identity) -> dict:
        return {
            **principal.model_dump(),
            "clearance": ROLE_CLEARANCE[principal.role].value,
            "provider": request.app.state.settings.provider,
            "embedding_model": request.app.state.embedder.name,
            "embedding_dimension": EMBEDDING_DIMENSION,
        }

    @app.get("/metrics", tags=["Operations"], summary="Steward-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        if principal.role != "steward":
            raise DomainError(403, "STEWARD_REQUIRED", "Metrics require a steward identity")
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.get(
        "/api/v1/code/{module}", tags=["Learning"], summary="Allowlisted source for Code Explained"
    )
    async def code(module: str, principal: Identity) -> dict[str, str]:
        relative = CODE_MODULES.get(module)
        if relative is None:
            raise DomainError(404, "MODULE_NOT_ALLOWED", "Module is not on the learning allowlist")
        return {
            "module": module,
            "path": f"backend/app/{relative}",
            "source": (APP_ROOT / relative).read_text(encoding="utf-8"),
        }

    async def accept(
        request: Request,
        response: Response,
        principal: Principal,
        *,
        tenant_id: str,
        caller_id: str,
        purpose: str,
        classification: Classification,
        filename: str,
        data: bytes,
        request_id: str | None,
        idempotency_key: str | None,
    ) -> IngestionJobView:
        check_identity(tenant_id, caller_id, principal)
        require_writer(principal)
        if not within_clearance(classification, ROLE_CLEARANCE[principal.role]):
            raise DomainError(
                403,
                "CLASSIFICATION_NOT_PERMITTED",
                f"Role {principal.role} cannot ingest {classification.value} content",
            )
        settings_ = request.app.state.settings
        if len(data) > settings_.max_document_bytes:
            raise DomainError(
                413, "DOCUMENT_TOO_LARGE", f"Limit is {settings_.max_document_bytes} bytes"
            )
        try:
            safe_name = sanitize_filename(filename)
        except PipelineFailure as failure:
            raise DomainError(422, failure.code, failure.message) from failure
        item = PipelineInput(
            tenant_id=principal.tenant_id,
            caller_id=principal.caller_id,
            filename=safe_name,
            data=data,
            classification=classification,
        )
        row, created = await request.app.state.runner.submit(
            principal,
            purpose=purpose,
            classification=classification,
            item=item,
            request_id=request_id or request.state.request_id,
            idempotency_key=idempotency_key,
        )
        response.status_code = 202 if created else 200
        response.headers["Location"] = f"/api/v1/ingestions/{row['id']}"
        return job_view(row)

    @app.post(
        "/api/v1/documents",
        response_model=IngestionJobView,
        status_code=202,
        tags=["Documents"],
        summary="Paste a document as text and start ingestion",
        response_description="Queued ingestion job. Poll its Location until a terminal status.",
    )
    async def submit_text(
        body: DocumentSubmission,
        request: Request,
        response: Response,
        principal: Identity,
        idempotency_key: OptionalIdempotencyKey = None,
    ):
        return await accept(
            request,
            response,
            principal,
            tenant_id=body.tenant_id,
            caller_id=body.caller_id,
            purpose=body.purpose,
            classification=body.classification,
            filename=body.filename,
            data=body.text.encode("utf-8"),
            request_id=body.request_id,
            idempotency_key=idempotency_key,
        )

    @app.post(
        "/api/v1/documents/upload",
        response_model=IngestionJobView,
        status_code=202,
        tags=["Documents"],
        summary="Upload one UTF-8 file (.txt, .md, .html) and start ingestion",
    )
    async def submit_upload(
        request: Request,
        response: Response,
        principal: Identity,
        file: Annotated[
            UploadFile, File(description="One .txt, .md, .markdown, .html or .htm file")
        ],
        tenant_id: Annotated[str, Form(min_length=1, max_length=80, pattern=TENANT_PATTERN)],
        caller_id: Annotated[str, Form(min_length=1, max_length=80, pattern=TENANT_PATTERN)],
        purpose: Annotated[str, Form(min_length=5, max_length=200)],
        classification: Annotated[Classification, Form()] = Classification.INTERNAL,
        idempotency_key: OptionalIdempotencyKey = None,
    ):
        limit = request.app.state.settings.max_document_bytes
        data = await file.read(limit + 1)
        return await accept(
            request,
            response,
            principal,
            tenant_id=tenant_id,
            caller_id=caller_id,
            purpose=purpose,
            classification=classification,
            filename=file.filename or "upload.txt",
            data=data,
            request_id=None,
            idempotency_key=idempotency_key,
        )

    @app.get(
        "/api/v1/ingestions",
        response_model=list[IngestionJobView],
        tags=["Documents"],
        summary="Latest 50 ingestion jobs in the authenticated tenant",
    )
    async def list_ingestions(request: Request, principal: Identity):
        rows = await request.app.state.jobs.list_recent(principal.tenant_id)
        return [job_view(row) for row in rows]

    @app.get(
        "/api/v1/ingestions/{job_id}",
        response_model=IngestionJobView,
        tags=["Documents"],
        summary="Job status with per-stage progress and evidence",
    )
    async def get_ingestion(job_id: str, request: Request, principal: Identity):
        row = await request.app.state.jobs.get(principal.tenant_id, job_id)
        if row is None:
            raise DomainError(404, "INGESTION_NOT_FOUND", "No ingestion job with that ID")
        return job_view(row)

    @app.post(
        "/api/v1/ingestions/{job_id}/cancel",
        response_model=IngestionJobView,
        tags=["Documents"],
        summary="Request cancellation before the next pipeline stage",
    )
    async def cancel_ingestion(job_id: str, request: Request, principal: Identity):
        require_writer(principal)
        jobs = request.app.state.jobs
        if not await jobs.request_cancel(principal.tenant_id, job_id):
            row = await jobs.get(principal.tenant_id, job_id)
            if row is None:
                raise DomainError(404, "INGESTION_NOT_FOUND", "No ingestion job with that ID")
            raise DomainError(409, "JOB_TERMINAL", "Job already finished")
        return job_view(await jobs.get(principal.tenant_id, job_id))

    @app.get(
        "/api/v1/documents",
        response_model=list[DocumentSummary],
        tags=["Documents"],
        summary="Ingested documents with chunk counts, within the caller's clearance",
    )
    async def list_documents(request: Request, principal: Identity):
        rows = await request.app.state.vectors.list_documents(
            principal.tenant_id, classes_for(principal)
        )
        return [
            DocumentSummary(**{**row, "classification": Classification(row["classification"])})
            for row in rows
        ]

    @app.get(
        "/api/v1/documents/{document_id}",
        response_model=DocumentDetail,
        tags=["Documents"],
        summary="Document metadata and redacted chunk previews",
    )
    async def get_document(document_id: str, request: Request, principal: Identity):
        row = await request.app.state.vectors.get_document(
            principal.tenant_id, document_id, classes_for(principal)
        )
        if row is None:
            raise DomainError(404, "DOCUMENT_NOT_FOUND", "No readable document with that ID")
        chunks = [
            ChunkPreview(
                chunk_index=chunk["chunk_index"],
                char_count=chunk["char_count"],
                classification=Classification(chunk["classification"]),
                pii_kinds=list(chunk["pii_kinds"] or []),
                preview=preview(chunk["content"]),
            )
            for chunk in row["chunks"]
        ]
        summary = {**row, "classification": Classification(row["classification"]), "chunks": chunks}
        return DocumentDetail(**summary)

    @app.delete(
        "/api/v1/documents/{document_id}",
        status_code=204,
        tags=["Documents"],
        summary="Delete a document and its chunks (retention and deletion control)",
    )
    async def delete_document(document_id: str, request: Request, principal: Identity):
        require_writer(principal)
        deleted = await request.app.state.vectors.delete_document(
            principal.tenant_id, document_id, classes_for(principal)
        )
        if not deleted:
            raise DomainError(404, "DOCUMENT_NOT_FOUND", "No deletable document with that ID")
        return Response(status_code=204)

    @app.post(
        "/api/v1/search",
        response_model=SearchResponse,
        tags=["Retrieval"],
        summary="Vector search over the caller's tenant and clearance",
    )
    async def search(body: SearchRequest, request: Request, principal: Identity):
        try:
            vector = (await request.app.state.embedder.embed([body.query]))[0]
        except PipelineFailure as failure:
            raise DomainError(503, failure.code, failure.message) from failure
        rows = await request.app.state.vectors.search(
            principal.tenant_id, vector, classes_for(principal), body.top_k
        )
        hits = [
            SearchHit(
                document_id=row["document_id"],
                filename=row["filename"],
                chunk_index=row["chunk_index"],
                classification=Classification(row["classification"]),
                score=round(float(row["score"]), 4),
                preview=preview(row["content"]),
            )
            for row in rows
        ]
        return SearchResponse(clearance=ROLE_CLEARANCE[principal.role], hits=hits)

    return app


app = create_app()
