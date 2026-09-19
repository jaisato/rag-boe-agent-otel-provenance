import json, zipfile, time
from pathlib import Path
from opentelemetry import trace
tracer=trace.get_tracer(__name__)

def create_zip(storage: Path, q: str, answer: str, citations: list, chunks: list, trace_id: str, mcp: dict):
    with tracer.start_as_current_span("provenance.zip"):
        outdir=storage/"provenance"; outdir.mkdir(parents=True, exist_ok=True)
        zp=outdir/f"resp_{time.strftime('%Y%m%d_%H%M%S')}_{trace_id[:8]}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("request.json", json.dumps({"q":q}, ensure_ascii=False, indent=2))
            z.writestr("answer.json", json.dumps({"answer":answer,"citations":citations}, ensure_ascii=False, indent=2))
            z.writestr("sources.json", json.dumps({"chunks":chunks,"mcp":mcp}, ensure_ascii=False, indent=2))
            z.writestr("trace.json", json.dumps({"trace_id": trace_id}, indent=2))
            for c in chunks:
                z.writestr(f"chunks/{c['boe_id']}_{c['chunk_sha256'][:12]}.txt", c["text"])
        return str(zp)
