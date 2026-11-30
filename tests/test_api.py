from fastapi.testclient import TestClient

from app.index import ingest_folder
from app.main import app


def test_healthz():
    c=TestClient(app)
    assert c.get('/healthz').json()['status']=='ok'

def test_ingest_folder(tmp_path, monkeypatch):
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    assert ingest_folder('data/boe_samples') >= 2


def test_ingest_rejects_path_outside_root(tmp_path, monkeypatch):
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    monkeypatch.setenv('APP_ENV', 'local')
    monkeypatch.delenv('RAG_API_KEY', raising=False)
    c=TestClient(app)
    r=c.post('/ingest', json={'folder': '/etc'})
    assert r.status_code == 400
    r=c.post('/ingest', json={'folder': 'data/../..'})
    assert r.status_code == 400
    r=c.post('/ingest', json={'folder': 'data/boe_samples'})
    assert r.status_code == 200 and r.json()['indexed_chunks'] >= 2


def test_ingest_folder_with_nul_byte_is_400_not_500(tmp_path, monkeypatch):
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    monkeypatch.setenv('APP_ENV', 'local')
    monkeypatch.delenv('RAG_API_KEY', raising=False)
    c=TestClient(app, raise_server_exceptions=False)
    for folder in ('data/\x00x', 'data/boe_samples\x00'):
        r=c.post('/ingest', json={'folder': folder})
        assert r.status_code == 400, (folder, r.status_code)
    assert not (tmp_path / 'index/chunks.json').exists()


def test_ingest_folder_too_long_or_symlink_loop_is_400_not_500(tmp_path, monkeypatch):
    # Vecinos del NUL: un nombre de más de 255 bytes (ENAMETOOLONG en is_dir) y un
    # bucle de enlaces dentro de INGEST_ROOT (RuntimeError en resolve() hasta 3.12).
    root=tmp_path / 'data'
    root.mkdir()
    (root / 'loop').symlink_to(root / 'loop')
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path / 'st'))
    monkeypatch.setenv('INGEST_ROOT', str(root))
    monkeypatch.setenv('APP_ENV', 'local')
    monkeypatch.delenv('RAG_API_KEY', raising=False)
    c=TestClient(app, raise_server_exceptions=False)
    for folder in (str(root / ('a' * 300)), str(root) + '/a' * 3000, str(root / 'loop'), str(root / 'loop' / 'x')):
        r=c.post('/ingest', json={'folder': folder})
        assert r.status_code == 400, (folder[-20:], r.status_code)
    assert not (tmp_path / 'st/index/chunks.json').exists()


def test_ingest_requires_key_outside_local(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'prod')
    monkeypatch.delenv('RAG_API_KEY', raising=False)
    c=TestClient(app)
    assert c.post('/ingest', json={}).status_code == 403
    monkeypatch.setenv('RAG_API_KEY', 'k')
    assert c.post('/ingest', json={}, headers={'x-api-key': 'bad'}).status_code == 401


def test_ask_bounds_k(monkeypatch):
    c=TestClient(app)
    assert c.post('/ask', json={'q': 'ley', 'k': -1}).status_code == 422
    assert c.post('/ask', json={'q': 'ley', 'k': 10**6}).status_code == 422


def test_provenance_zip_sanitizes_names(tmp_path):
    import zipfile

    from app.provenance import create_zip
    chunk={'boe_id': '../../evil', 'chunk_sha256': 'a'*64, 'text': 'x'}
    z1=create_zip(tmp_path, 'q', 'a', [], [chunk], 'no-trace', {})
    z2=create_zip(tmp_path, 'q', 'a', [], [chunk], 'no-trace', {})
    assert z1 != z2
    names=zipfile.ZipFile(z1).namelist()
    assert all('..' not in n.split('/') and not n.startswith('/') for n in names)
    assert any(n.startswith('chunks/') and n.count('/') == 1 for n in names)


def test_provenance_zips_are_capped(tmp_path, monkeypatch):
    import os

    from app.provenance import create_zip
    monkeypatch.setenv('PROVENANCE_MAX_FILES', '3')
    paths=[]
    for i in range(5):
        p=create_zip(tmp_path, 'q', 'a', [], [], 'no-trace', {})
        os.utime(p, (1_000_000 + i, 1_000_000 + i))
        paths.append(p)
    left=sorted(str(p) for p in (tmp_path / 'provenance').glob('resp_*.zip'))
    assert left == sorted(paths[-3:])


def test_ingest_non_ascii_api_key_is_401_not_500(monkeypatch):
    monkeypatch.setenv('RAG_API_KEY', 'k')
    c=TestClient(app, raise_server_exceptions=False)
    r=c.post('/ingest', json={}, headers={'x-api-key': b'clave-\xc3\xb1'})
    assert r.status_code == 401


def test_ingest_accepts_correct_non_ascii_api_key(tmp_path, monkeypatch):
    from app.main import _api_key_matches
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    monkeypatch.setenv('RAG_API_KEY', 'clave-ñ')
    c=TestClient(app, raise_server_exceptions=False)
    ok=c.post('/ingest', json={'folder': 'data/boe_samples'}, headers={'x-api-key': b'clave-\xc3\xb1'})
    assert ok.status_code == 200
    bad=c.post('/ingest', json={'folder': 'data/boe_samples'}, headers={'x-api-key': b'clave-n'})
    assert bad.status_code == 401
    assert _api_key_matches('Ā', 'clave-ñ') is False


def test_ingest_rejects_symlink_escaping_ingest_root(tmp_path, monkeypatch):
    import json
    import os

    import pytest
    if not hasattr(os, 'symlink'):
        pytest.skip('sin symlinks')
    root = tmp_path / 'data'
    docs = root / 'docs'
    docs.mkdir(parents=True)
    secret = tmp_path / 'secret.json'
    secret.write_text(json.dumps({'boe_id': 'x', 'title': 't', 'url': 'u', 'text': 'Artículo 1. secreto'}))
    (docs / 'leak.json').symlink_to(secret)
    monkeypatch.setenv('INGEST_ROOT', str(root))
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path / 'store'))
    monkeypatch.setenv('RAG_API_KEY', 'k')
    c=TestClient(app)
    r=c.post('/ingest', json={'folder': str(docs)}, headers={'x-api-key': 'k'})
    assert r.status_code == 400
    assert not (tmp_path / 'store/index/chunks.json').exists()


def _indexed_client(tmp_path, monkeypatch):
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    monkeypatch.delenv('MCP_BOE_URL', raising=False)
    ingest_folder('data/boe_samples')
    return TestClient(app)


def test_ask_is_closed_without_key_outside_local(tmp_path, monkeypatch):
    c = _indexed_client(tmp_path, monkeypatch)
    monkeypatch.delenv('RAG_API_KEY', raising=False)
    monkeypatch.setenv('APP_ENV', 'production')
    assert c.post('/ask', json={'q': 'plazo de recurso'}).status_code == 403
    monkeypatch.setenv('APP_ENV', 'local')
    assert c.post('/ask', json={'q': 'plazo de recurso'}).status_code == 200


def test_ask_requires_api_key_when_configured_and_redacts_question_from_spans(tmp_path, monkeypatch):
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(exporter))
    c = _indexed_client(tmp_path, monkeypatch)
    monkeypatch.setenv('RAG_API_KEY', 'secret-ask')
    pregunta = 'consulta con DNI 12345678Z sobre el plazo'
    assert c.post('/ask', json={'q': pregunta}).status_code == 401
    ok = c.post('/ask', json={'q': pregunta}, headers={'x-api-key': 'secret-ask'})
    assert ok.status_code == 200
    spans = exporter.get_finished_spans()
    assert any(s.name == 'rag.ask' for s in spans)
    # Ni la pregunta (puede llevar datos personales) ni la clave viajan en los spans
    for span in spans:
        blob = span.name + repr(dict(span.attributes or {})) + repr([dict(e.attributes or {}) for e in span.events])
        assert '12345678Z' not in blob and 'secret-ask' not in blob


def test_mcp_url_span_attribute_drops_credentials():
    from app.agent import _safe_origin

    assert _safe_origin("https://user:secret@mcp.example:8443/tool?token=abc") == "https://mcp.example:8443"
    assert _safe_origin("http://host.docker.internal/mcp") == "http://host.docker.internal"
    assert _safe_origin("http://[::1") == "invalid"


def test_mcp_failure_does_not_leak_url_credentials(monkeypatch):
    import asyncio

    import httpx
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from app import agent

    secret_url = "https://user:pw-secreta@mcp.example/tool?token=tok-secreto"

    def handler(request):
        return httpx.Response(401, request=request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(agent.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(agent, "tracer", provider.get_tracer("test"))
    monkeypatch.setenv("MCP_BOE_URL", secret_url)

    res = asyncio.run(agent.mcp_search("ley"))

    assert res["available"] is False and res["error"] == "mcp http 401"
    (span,) = exporter.get_finished_spans()
    blob = (repr(dict(span.attributes)) + repr(span.status.description)
            + repr([dict(e.attributes or {}) for e in span.events]))
    assert "pw-secreta" not in blob and "tok-secreto" not in blob
    assert span.attributes["error.type"] == "HTTPStatusError"


def test_otlp_https_endpoint_is_not_forced_insecure(monkeypatch):
    from app import observability

    captured = {}

    class FakeExporter:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.delenv("OTEL_TRACES_EXPORTER", raising=False)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "https://collector.example:4317")
    monkeypatch.setattr(observability, "OTLPSpanExporter", FakeExporter)
    assert isinstance(observability.build_span_exporter(), FakeExporter)
    assert "insecure" not in captured
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "none")
    assert observability.build_span_exporter() is None
