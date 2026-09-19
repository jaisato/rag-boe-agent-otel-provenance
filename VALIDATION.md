# Validación de correcciones

Una carpeta de ingesta vacía o inexistente no puede borrar el índice anterior.

3 pruebas del índice; integración MCP pendiente.

Comando desde la raíz del proyecto (con pytest y las dependencias de desarrollo instaladas):

```bash
PYTHONPATH=. python -m pytest -q tests/test_index.py
```
