import os
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .agent import mcp_search, synthesize_answer
from .index import ingest_folder, retrieve, storage_dir
from .observability import (
    CITATIONS_MISSING,
    RAG_LATENCY,
    RAG_REQUESTS,
    RAG_RETRIEVED,
    setup_otel,
)
from .provenance import create_zip

app=FastAPI(title="RAG BOE Agent OTEL Provenance", version="1.0.0")
tracer=setup_otel(app)

class AskRequest(BaseModel):
    q: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20)

class IngestRequest(BaseModel):
    folder: str = "data/boe_samples"

@app.get("/healthz")
def healthz(): return {"status":"ok"}

@app.get("/metrics")
def metrics(): return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

def _api_key_matches(received: str, expected: str) -> bool:
    # Starlette decodifica las cabeceras como latin-1: `encode("latin-1")` recupera
    # los bytes originales, que se comparan con la clave configurada en UTF-8.
    # compare_digest(str, str) lanzaba TypeError con no-ASCII (500 en vez de 401).
    try:
        raw = received.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return secrets.compare_digest(raw, expected.encode("utf-8"))

def _require_api_key(x_api_key: str | None) -> None:
    expected = os.getenv("RAG_API_KEY")
    if expected:
        if x_api_key is None or not _api_key_matches(x_api_key, expected):
            raise HTTPException(status_code=401, detail="invalid api key")
    elif os.getenv("APP_ENV") != "local":
        # Fail-closed, para /ingest y para /ask: sin clave solo se permite en local.
        # /ingest reescribe el índice; /ask consume el LLM/MCP y escribe un ZIP de
        # procedencia en disco por pregunta, así que tampoco debe quedar abierto a
        # cualquiera en un despliegue (antes solo exigía clave si estaba definida).
        raise HTTPException(status_code=403, detail="RAG_API_KEY not configured")

def _ingest_root() -> Path:
    return Path(os.getenv("INGEST_ROOT", "data")).resolve()

def _resolve_ingest_folder(folder: str) -> Path:
    # Evita path traversal: la API solo puede ingerir dentro de INGEST_ROOT.
    root = _ingest_root()
    try:
        target = Path(folder).resolve()
    except (ValueError, RuntimeError) as exc:
        # Un NUL en la ruta ("data/\u0000x" es JSON válido): resolve() lanza
        # ValueError (embedded null byte) y, fuera del try de /ingest, era un 500.
        # RuntimeError: bucle de enlaces simbólicos (resolve() hasta Python 3.12).
        raise HTTPException(status_code=400, detail="folder no es una ruta válida") from exc
    if not target.is_relative_to(root):
        raise HTTPException(status_code=400, detail="folder fuera de INGEST_ROOT")
    return target

@app.post("/ingest")
def ingest(req: IngestRequest, x_api_key: str | None = Header(default=None)):
    _require_api_key(x_api_key)
    folder = _resolve_ingest_folder(req.folder)
    try:
        n=ingest_folder(str(folder), allowed_root=_ingest_root())
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"indexed_chunks": n}

@app.post("/ask")
async def ask(req: AskRequest, x_api_key: str | None = Header(default=None)):
    _require_api_key(x_api_key)
    start=time.perf_counter()
    with tracer.start_as_current_span("rag.ask") as span:
        span.set_attribute("rag.question.length", len(req.q))
        span.set_attribute("rag.top_k", req.k)
        try:
            # retrieve() lee y puntúa todo el índice y create_zip() escribe en disco:
            # ambos son síncronos y, llamados tal cual desde este endpoint async,
            # bloqueaban el event loop (y con él /healthz, /metrics y el resto de
            # peticiones) durante cada consulta.
            with tracer.start_as_current_span("rag.retrieve"):
                chunks=await run_in_threadpool(retrieve, req.q, req.k)
            RAG_RETRIEVED.set(len(chunks))
            with tracer.start_as_current_span("rag.rerank"):
                chunks=sorted(chunks, key=lambda c:c["score"], reverse=True)
            mcp=await mcp_search(req.q)
            answer,citations=synthesize_answer(req.q,chunks,mcp)
            if not citations: CITATIONS_MISSING.inc()
            ctx=trace.get_current_span().get_span_context()
            trace_id=format(ctx.trace_id, "032x") if ctx.trace_id else "no-trace"
            zp=await run_in_threadpool(create_zip, storage_dir(), req.q, answer, citations, chunks, trace_id, mcp)
            RAG_REQUESTS.labels(status="ok").inc()
            return {"answer":answer,"trace_id":trace_id,"citations":citations,"provenance_zip":zp}
        except Exception as exc:
            span.record_exception(exc); RAG_REQUESTS.labels(status="error").inc(); raise
        finally:
            RAG_LATENCY.observe(time.perf_counter()-start)
