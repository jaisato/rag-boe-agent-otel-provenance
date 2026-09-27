import hashlib, json, math, re, os, tempfile
from pathlib import Path

DIM = 64

def storage_dir() -> Path:
    return Path(os.getenv("STORAGE_DIR", "storage"))

def sha(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip()).lower().encode()).hexdigest()

def embed(text: str) -> list[float]:
    vec=[0.0]*DIM
    for tok in re.findall(r"\w+", text.lower()):
        h=int(hashlib.sha256(tok.encode()).hexdigest(),16)
        vec[h % DIM] += 1.0
    norm=math.sqrt(sum(x*x for x in vec)) or 1.0
    return [x/norm for x in vec]

def cosine(a,b):
    return sum(x*y for x,y in zip(a,b))

def split_chunks(text: str) -> list[str]:
    parts = re.split(r"(?=Artículo \d+\.)|(?=Disposición )", text)
    return [p.strip() for p in parts if p.strip()]

def ingest_folder(folder: str, allowed_root: str | Path | None = None):
    source = Path(folder)
    if not source.is_dir():
        raise FileNotFoundError(f"No existe el directorio de ingesta: {folder}")
    files = sorted(source.glob("*.json"))
    if not files:
        raise ValueError("El directorio no contiene documentos JSON")
    docs=[]
    root = Path(allowed_root).resolve() if allowed_root is not None else None
    for p in files:
        # Un *.json que es enlace simbólico hacia fuera de la raíz permitida no se sigue.
        resolved = p.resolve()
        if root is not None and not resolved.is_relative_to(root):
            raise ValueError(f"{p.name} apunta fuera del directorio permitido")
        d=json.loads(resolved.read_text(encoding="utf-8"))
        for i,ch in enumerate(split_chunks(d["text"])):
            docs.append({"boe_id":d["boe_id"],"title":d["title"],"url":d["url"],"chunk_id":i,"text":ch,"chunk_sha256":sha(ch),"embedding":embed(ch)})
    out=storage_dir()/"index"/"chunks.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Escritura atómica: un /ask concurrente nunca lee un índice a medio escribir.
    # Temporal único por escritura para que dos /ingest concurrentes no compartan fichero.
    tmp=None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=out.parent, prefix=".chunks.", suffix=".tmp", delete=False) as fh:
            tmp=Path(fh.name)
            fh.write(json.dumps(docs, ensure_ascii=False, indent=2))
        os.replace(tmp, out)
    except BaseException:
        # Si falla la escritura (disco lleno, etc.) o el rename, no dejar el temporal.
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise
    return len(docs)

def load_index():
    p=storage_dir()/"index"/"chunks.json"
    if not p.exists(): return []
    return json.loads(p.read_text(encoding="utf-8"))

def retrieve(q: str, k: int=5):
    qv=embed(q); docs=load_index()
    terms=set(t for t in re.findall(r"\w+", q.lower()) if len(t)>2)
    scored=[]
    for d in docs:
        lex=sum(d["text"].lower().count(t) for t in terms)
        scored.append((cosine(qv,d["embedding"])+0.05*lex,d))
    return [d|{"score":s} for s,d in sorted(scored, key=lambda x:x[0], reverse=True)[:k]]
