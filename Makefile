.PHONY: up up-obs down ingest ask test logs
up:
	docker compose up -d --build
up-obs:
	docker compose --profile observability up -d --build
down:
	docker compose --profile observability down -v
ingest:
	docker compose exec api python scripts/ingest_boe.py data/boe_samples
ask:
	curl -s -X POST http://localhost:8080/ask -H "Content-Type: application/json" -d '{"q":"¿Qué regula el artículo 1 de la Ley 9/2017?"}' | jq
# Igual que el CI y fuera de Docker: la imagen no lleva tests/ (.dockerignore) ni pytest.
test:
	python -m pytest -o pythonpath=. -q
logs:
	docker compose logs -f api
