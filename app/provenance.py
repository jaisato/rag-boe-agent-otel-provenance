import json
import re
import time
import uuid
import zipfile
from pathlib import Path

from opentelemetry import trace

tracer=trace.get_tracer(__name__)

def create_zip(storage: Path, q: str, answer: str, citations: list, chunks: list, trace_id: str, mcp: dict):
    with tracer.start_as_current_span("provenance.zip"):
        outdir=storage/"provenance"; outdir.mkdir(parents=True, exist_ok=True)
        # Sufijo aleatorio: sin él, dos peticiones en el mismo segundo sin traza
        # ("no-trace") sobrescribían el mismo ZIP de procedencia.
        zp=outdir/f"resp_{time.strftime('%Y%m%d_%H%M%S')}_{trace_id[:8]}_{uuid.uuid4().hex[:8]}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("request.json", json.dumps({"q":q}, ensure_ascii=False, indent=2))
            z.writestr("answer.json", json.dumps({"answer":answer,"citations":citations}, ensure_ascii=False, indent=2))
            z.writestr("sources.json", json.dumps({"chunks":chunks,"mcp":mcp}, ensure_ascii=False, indent=2))
            z.writestr("trace.json", json.dumps({"trace_id": trace_id}, indent=2))
            for c in chunks:
                # boe_id viene de los datos ingeridos: se sanea para evitar entradas
                # tipo "../x" (zip slip) al extraer el paquete.
                safe_id=re.sub(r"[^A-Za-z0-9._-]", "_", str(c["boe_id"])).lstrip(".") or "doc"
                z.writestr(f"chunks/{safe_id}_{c['chunk_sha256'][:12]}.txt", c["text"])
        return str(zp)
