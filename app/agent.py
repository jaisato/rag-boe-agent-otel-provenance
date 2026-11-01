import os

import httpx
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

tracer = trace.get_tracer(__name__)

def _safe_origin(url: str) -> str:
    """Solo esquema+host+puerto: la URL configurada puede llevar credenciales
    (user:pass@ o ?token=) que no deben acabar en el backend de trazas."""
    try:
        parsed=httpx.URL(url)
    except Exception:  # noqa: BLE001  # una URL inválida falla después, dentro del try del span
        return "invalid"
    port="" if parsed.port is None else f":{parsed.port}"
    return f"{parsed.scheme}://{parsed.host}{port}"

def _error_summary(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"mcp http {exc.response.status_code}"
    return f"mcp {type(exc).__name__}"

async def mcp_search(query: str):
    url=os.getenv("MCP_BOE_URL")
    if not url: return {"available": False, "data": []}
    payload={"jsonrpc":"2.0","id":"rag-agent","method":"tool.invoke","params":{"tool":"search_boedoc","input":{"query":query,"lang":"es"}}}
    with tracer.start_as_current_span("agent.mcp_search") as span:
        span.set_attribute("mcp.url", _safe_origin(url))
        try:
            headers={}
            if os.getenv("MCP_API_KEY"):
                headers["x-api-key"]=os.environ["MCP_API_KEY"]
            async with httpx.AsyncClient(timeout=3) as client:
                r=await client.post(url, json=payload, headers=headers)
                r.raise_for_status()
                body=r.json()
                if body.get("error"):
                    return {"available": False, "error": body["error"].get("message", "mcp error"), "data": []}
                return {"available": True, "data": body.get("result",{}).get("data",[])}
        except Exception as exc:  # noqa: BLE001  # MCP es opcional: cualquier fallo queda en el span y degrada a available=False
            # Ni record_exception ni str(exc): los errores de httpx incluyen la URL
            # completa (con user:pass@ o ?token=), que acabaría en el backend de
            # trazas y en sources.json del ZIP de procedencia. Solo se guarda un
            # resumen sin URL.
            summary = _error_summary(exc)
            span.set_attribute("error.type", type(exc).__qualname__)
            span.set_status(Status(StatusCode.ERROR, summary))
            return {"available": False, "error": summary, "data": []}

def synthesize_answer(q: str, chunks: list[dict], mcp: dict):
    if not chunks:
        return "No hay documentos indexados suficientes para responder con fundamento.", []
    top=chunks[0]
    answer=(f"Según el documento {top['boe_id']} ({top['title']}), el fragmento más relevante indica: "
            f"{top['text'][:650]}")
    citations=[{"boe_id":c["boe_id"],"title":c["title"],"url":c["url"],"chunk_sha256":c["chunk_sha256"],"score":c["score"]} for c in chunks]
    if mcp.get("available") and mcp.get("data"):
        answer += "\n\nLa tool MCP BOE también devolvió resultados compatibles para contraste."
    return answer, citations
