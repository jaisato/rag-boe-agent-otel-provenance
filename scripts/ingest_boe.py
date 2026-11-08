import sys
from pathlib import Path

# `python scripts/ingest_boe.py` (make ingest, README) pone scripts/ en sys.path,
# no la raíz del proyecto: sin esto, `from app.index import ...` fallaba con
# ModuleNotFoundError dentro y fuera del contenedor.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.index import ingest_folder

folder=sys.argv[1] if len(sys.argv)>1 else "data/boe_samples"
print({"indexed_chunks": ingest_folder(folder)})
