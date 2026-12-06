# Demo B · RAG BOE + Agente + OTEL + Provenance ZIP

API FastAPI que implementa un RAG jurídico mínimo sobre documentos BOE de ejemplo. Incluye un agente que puede llamar una tool MCP externa compatible con la Demo A, trazas OpenTelemetry, métricas Prometheus y generación automática de un ZIP de procedencia por respuesta.

## Qué hace

1. Ingiera documentos BOE desde `data/boe_samples`.
2. Segmenta texto por artículos/disposiciones.
3. Calcula embeddings deterministas ligeros para demo local.
4. Recupera chunks relevantes y aplica reranking léxico. Cada chunk se representa con el título de su norma ("Artículo 1" existe en todas las leyes) y solo se cita si contiene algún término de la pregunta (sin palabras vacías): si ninguno lo tiene, la respuesta dice que no hay fundamento y no lleva citas. Tras actualizar, vuelve a ejecutar `make ingest` para recalcular los embeddings con el título.
5. Genera una respuesta extractiva con citas.
6. Opcionalmente llama al servidor MCP de la Demo A.
7. Empaqueta un ZIP de procedencia con pregunta, fuentes, chunks, hashes, respuesta y `trace_id`.

## Arranque local WSL2

```bash
cp .env.example .env
make up
make ingest
make ask
```

Consulta manual:

```bash
curl -s -X POST http://localhost:8080/ask \
  -H "Content-Type: application/json" \
  -d '{"q":"¿Qué regula el artículo 1 de la Ley 9/2017?"}' | jq
```

## Observabilidad

```bash
make up-obs
```

URLs:

- API: `http://localhost:8080`
- Prometheus: `http://localhost:9091`
- Grafana: `http://localhost:3001` (`admin/admin`)
- OTEL Collector: `4317/4318`

Métricas:

- `rag_requests_total`
- `rag_latency_seconds`
- `rag_retrieved_chunks`
- `rag_citations_missing_total`

Spans:

- `rag.ask`
- `rag.retrieve`
- `rag.rerank`
- `agent.mcp_search`
- `provenance.zip`

## Ejecutar tests

Como en el CI, fuera de Docker (la imagen no lleva `tests/` ni pytest):

```bash
pip install -r requirements-dev.txt
make test
```

## Integración con Demo A

Arranca la Demo A en `http://localhost:8000` y configura:

```bash
MCP_BOE_URL=http://host.docker.internal:8000/mcp/tool.invoke
```

En Linux/WSL2 con Docker puede ser más fiable usar la red de Compose o la IP del host. Para una demo simple, el RAG funciona aunque el MCP no esté disponible: registrará el fallo y responderá con el índice local.

## Despliegue producción Docker

```bash
cp .env.example .env.prod
# Edita .env.prod y define RAG_API_KEY con un secreto largo (p. ej. `openssl rand -hex 32`).
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

`docker-compose.prod.yml` fuerza `APP_ENV=production` (aunque `.env.prod` herede `APP_ENV=local` de `.env.example`) y se niega a arrancar si `RAG_API_KEY` está vacía, de modo que ni `/ingest` ni `/ask` quedan sin autenticación en producción: fuera de `APP_ENV=local`, sin `RAG_API_KEY` los dos responden 403.

La imagen se ejecuta sin root (uid 1000). Un volumen `rag_storage` o un `./storage` creados con una imagen anterior (que corría como root) tienen ficheros de root: dales dueño una vez antes de actualizar, p. ej. `docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm --user root api chown -R 1000:1000 /app/storage` (en desarrollo, `sudo chown -R 1000:1000 storage`).

Recomendado en producción:

- Proxy Caddy/Nginx con TLS.
- Volumen persistente para `storage/`. Solo se conservan los `PROVENANCE_MAX_FILES` ZIP de procedencia más recientes (1000 por defecto): `/ask` lo usa cualquier cliente con la clave (o cualquiera, en local sin clave) y, sin tope, cada pregunta ocupaba disco para siempre.
- Sustituir embeddings deterministas por `BAAI/bge-m3` o `intfloat/multilingual-e5-small`.
- Sustituir generación extractiva por modelo servido en vLLM/TGI.
- Añadir rate limiting y límites de tamaño de ingesta (la autenticación por `RAG_API_KEY` ya cubre `/ingest` y `/ask`).

## Paquete de procedencia

Cada respuesta devuelve `provenance_zip`, por ejemplo:

```json
{
  "answer": "...",
  "trace_id": "...",
  "citations": [{"boe_id":"BOE-A-2017-12902", "chunk_sha256":"..."}],
  "provenance_zip": "storage/provenance/resp_....zip"
}
```

El ZIP contiene:

- `request.json`
- `answer.json`
- `sources.json`
- `trace.json`
- `chunks/*.txt`

## Limitaciones de la demo

Es intencionadamente ligera y reproducible. No pretende ser asesoramiento jurídico ni sustituir un LLM jurídico de producción. La generación es extractiva para mantener costes cero en local.

## Licencia

[MIT](LICENSE).
