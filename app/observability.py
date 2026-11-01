import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from prometheus_client import Counter, Gauge, Histogram

RAG_REQUESTS = Counter("rag_requests_total", "Total RAG requests", ["status"])
RAG_LATENCY = Histogram("rag_latency_seconds", "RAG latency")
RAG_RETRIEVED = Gauge("rag_retrieved_chunks", "Chunks retrieved in last request")
CITATIONS_MISSING = Counter("rag_citations_missing_total", "Responses without citations")

def build_span_exporter():
    """Exportador según la configuración estándar de OpenTelemetry.

    Con endpoint OTLP **no** se fuerza ``insecure=True`` (antes sí, y un endpoint
    ``https://`` remoto recibía las trazas sin TLS): decide el propio exportador por
    el esquema de la URL y por ``OTEL_EXPORTER_OTLP[_TRACES]_INSECURE``.
    ``OTEL_TRACES_EXPORTER=none`` desactiva la exportación (tests, sin collector).
    """
    if os.getenv("OTEL_TRACES_EXPORTER", "").strip().lower() == "none":
        return None
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        return OTLPSpanExporter(endpoint=endpoint)
    return ConsoleSpanExporter()

def setup_otel(app):
    provider = TracerProvider(resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "rag-boe-agent-otel-provenance")}))
    exporter = build_span_exporter()
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
    return trace.get_tracer(__name__)
