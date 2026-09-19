import os, time
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from opentelemetry import trace
from .observability import setup_otel, RAG_REQUESTS, RAG_LATENCY, RAG_RETRIEVED, CITATIONS_MISSING
from .index import retrieve, ingest_folder, storage_dir
from .agent import mcp_search, synthesize_answer
from .provenance import create_zip

app=FastAPI(title="RAG BOE Agent OTEL Provenance", version="1.0.0")
tracer=setup_otel(app)

class AskRequest(BaseModel):
    q: str
    k: int = 5

class IngestRequest(BaseModel):
    folder: str = "data/boe_samples"

@app.get("/healthz")
def healthz(): return {"status":"ok"}

@app.get("/metrics")
def metrics(): return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.post("/ingest")
def ingest(req: IngestRequest):
    n=ingest_folder(req.folder)
    return {"indexed_chunks": n}

@app.post("/ask")
async def ask(req: AskRequest):
    start=time.perf_counter()
    with tracer.start_as_current_span("rag.ask") as span:
        span.set_attribute("rag.question", req.q)
        try:
            with tracer.start_as_current_span("rag.retrieve"):
                chunks=retrieve(req.q, req.k)
            RAG_RETRIEVED.set(len(chunks))
            with tracer.start_as_current_span("rag.rerank"):
                chunks=sorted(chunks, key=lambda c:c["score"], reverse=True)
            mcp=await mcp_search(req.q)
            answer,citations=synthesize_answer(req.q,chunks,mcp)
            if not citations: CITATIONS_MISSING.inc()
            ctx=trace.get_current_span().get_span_context()
            trace_id=format(ctx.trace_id, "032x") if ctx.trace_id else "no-trace"
            zp=create_zip(storage_dir(), req.q, answer, citations, chunks, trace_id, mcp)
            RAG_REQUESTS.labels(status="ok").inc()
            return {"answer":answer,"trace_id":trace_id,"citations":citations,"provenance_zip":zp}
        except Exception as exc:
            span.record_exception(exc); RAG_REQUESTS.labels(status="error").inc(); raise
        finally:
            RAG_LATENCY.observe(time.perf_counter()-start)
