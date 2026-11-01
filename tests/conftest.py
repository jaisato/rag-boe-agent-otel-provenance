import os

# Sin collector en los tests: evita que el ConsoleSpanExporter escriba en un
# stdout ya cerrado al terminar pytest.
os.environ.setdefault("OTEL_TRACES_EXPORTER", "none")
