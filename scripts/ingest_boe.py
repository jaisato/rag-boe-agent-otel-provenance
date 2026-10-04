import sys

from app.index import ingest_folder

folder=sys.argv[1] if len(sys.argv)>1 else "data/boe_samples"
print({"indexed_chunks": ingest_folder(folder)})
