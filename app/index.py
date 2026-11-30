import hashlib
import json
import math
import os
import re
import stat
import tempfile
import threading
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

# Encabezados de artículo ("Artículo 2.", "Artículo 2 bis.") y de disposición
# ("Disposición adicional primera.", "... trigésima primera.", "... derogatoria
# única."). Antes se cortaba en cualquier "Disposición ": una remisión dentro
# del texto ("conforme a la Disposición adicional primera, ...") partía el
# artículo por la mitad y pegaba su resto, sin encabezado, al siguiente; y
# "Artículo 2 bis." no se separaba del artículo anterior.
# El ordinal es opcional y admite hasta tres palabras: sin él ("Disposición
# derogatoria.", "Disposición final.", habituales en normas antiguas) o con tres
# ("... adicional centésima vigésima primera.") la disposición no se separaba y
# quedaba pegada, sin encabezado propio, a la unidad anterior.
# "Artículo único." (el de casi todos los reales decretos de aprobación y de las
# leyes de modificación) tampoco se separaba: quedaba pegado al preámbulo.
_HEADING = re.compile(
    r"(?=Artículo (?:\d+(?: (?:bis|ter|quater|quinquies))?|único)\.)"
    r"|(?=Disposición (?:adicional|transitoria|derogatoria|final)(?: [a-záéíóúñ]+){0,3}\.)"
)

def split_chunks(text: str) -> list[str]:
    parts = _HEADING.split(text)
    return [p.strip() for p in parts if p.strip()]

# Palabras vacías de más de dos letras (las de una o dos ya se descartan por
# longitud). Sin esta lista, "los", "las", "del" o "que" aparecen en casi todos
# los fragmentos y bastaban para dar por "respaldado" cualquier fragmento.
STOPWORDS = frozenset({
    "ante", "bajo", "cada", "como", "cómo", "con", "contra", "cual", "cuál", "cuales",
    "cuáles", "cuando", "cuándo", "del", "desde", "donde", "dónde", "durante", "entre",
    "esa", "esas", "ese", "eso", "esos", "esta", "está", "están", "estas", "este", "esto",
    "estos", "hay", "las", "los", "mas", "más", "mediante", "muy", "para", "pero", "por",
    "que", "qué", "quien", "quién", "quienes", "según", "sin", "sobre", "son", "sus", "tal",
    "también", "tras", "una", "unas", "uno", "unos",
})

def _query_terms(q: str) -> set[str]:
    return {t for t in re.findall(r"\w+", q.lower()) if len(t) > 2 and t not in STOPWORDS}

def _query_acronyms(q: str) -> set[str]:
    """Siglas de dos letras de la pregunta, tal como están escritas ("UE", "CE", "RD").

    _query_terms descarta por longitud lo que tenga una o dos letras, y con ello
    las siglas: en "¿Qué es la UE?" no quedaba ningún término y ningún fragmento
    tenía respaldo, ni siquiera el que define la UE. Solo cuentan en mayúsculas,
    y retrieve las busca tal cual y como palabra completa: en minúsculas, "ue" es
    subcadena de "que" o "lengua", y "es" o "la" no son siglas. Si las palabras
    largas de la pregunta también van todas en mayúsculas, las mayúsculas no
    distinguen una sigla y no se usan: "DE" o "EL" casarían con cualquier
    encabezado en mayúsculas y darían respaldo a una pregunta que no lo tiene.
    """
    words = [t for t in re.findall(r"\w+", q) if t.isalpha()]
    longer = [t for t in words if len(t) > 2]
    if longer and all(t.isupper() for t in longer):
        return set()
    return {t for t in words if len(t) == 2 and t.isupper()}

def _chunk_context(title: str, text: str) -> str:
    """Texto con el que se representa un fragmento: título del documento + texto.

    El fragmento suelto no dice a qué norma pertenece ("Artículo 1. Objeto..."
    existe en casi todas las leyes): sin el título, "artículo 1 de la Ley 9/2017"
    no tenía nada que casara con "9/2017" y salía antes el artículo 1 de otra ley.
    """
    return f"{title}\n{text}"

def _read_confined(path: Path, root: Path | None) -> str:
    """Lee `path` una sola vez; con `root`, solo si sigue confinado en él.

    Un *.json que es (o pasa a ser) enlace simbólico hacia fuera de la raíz no se
    sigue: se comprueba la ruta resuelta, se abre con O_NOFOLLOW y se verifica la
    ruta real del descriptor abierto (/proc/self/fd en Linux, que también detecta
    un directorio padre cambiado por un enlace) antes de leer del propio fd.
    """
    if root is None:
        return path.read_text(encoding="utf-8")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{path.name} apunta fuera del directorio permitido")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(resolved, flags)
    except OSError as exc:
        # ELOOP: el fichero se cambió por un enlace simbólico tras la comprobación.
        raise ValueError(f"{path.name} no se puede abrir de forma segura: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path.name} no es un fichero regular")
        fd_link = Path(f"/proc/self/fd/{fd}")
        if fd_link.is_symlink() and not Path(os.readlink(fd_link)).is_relative_to(root):
            raise ValueError(f"{path.name} apunta fuera del directorio permitido")
        return handle.read().decode("utf-8")

def ingest_folder(folder: str, allowed_root: str | Path | None = None):
    source = Path(folder)
    # os.path.isdir y no Path.is_dir: este lanza OSError con un nombre demasiado largo.
    if not os.path.isdir(source):
        raise FileNotFoundError(f"No existe el directorio de ingesta: {folder}")
    files = sorted(source.glob("*.json"))
    if not files:
        raise ValueError("El directorio no contiene documentos JSON")
    docs=[]
    root = Path(allowed_root).resolve() if allowed_root is not None else None
    for p in files:
        d=json.loads(_read_confined(p, root))
        # Un JSON sin los campos esperados era un KeyError (500 en /ingest).
        if not isinstance(d, dict) or not all(isinstance(d.get(k), str) for k in ("boe_id","title","url","text")):
            raise ValueError(f"{p.name} debe ser un objeto con boe_id, title, url y text (texto)")
        for i,ch in enumerate(split_chunks(d["text"])):
            docs.append({"boe_id":d["boe_id"],"title":d["title"],"url":d["url"],"chunk_id":i,"text":ch,"chunk_sha256":sha(ch),"embedding":embed(_chunk_context(d["title"], ch))})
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

_INDEX_CACHE: dict = {"key": None, "docs": []}
_INDEX_LOCK = threading.Lock()

def load_index():
    """Devuelve el índice, releyéndolo solo si el fichero ha cambiado.

    Antes cada /ask leía y parseaba chunks.json completo (con los embeddings).
    /ingest lo sustituye con os.replace (inodo nuevo), así que la clave
    (ruta, inodo, mtime, tamaño) detecta cualquier reindexado. La lista devuelta
    es compartida: los llamadores no deben mutarla.
    """
    p=storage_dir()/"index"/"chunks.json"
    try:
        st=p.stat()
    except FileNotFoundError:
        return []
    key=(str(p.resolve()), st.st_ino, st.st_mtime_ns, st.st_size)
    with _INDEX_LOCK:
        if _INDEX_CACHE["key"] == key:
            return _INDEX_CACHE["docs"]
    docs=json.loads(p.read_text(encoding="utf-8"))
    with _INDEX_LOCK:
        _INDEX_CACHE.update(key=key, docs=docs)
    return docs

def retrieve(q: str, k: int=5):
    """Fragmentos con respaldo léxico para `q`, ordenados por puntuación.

    La señal léxica es cuántos términos distintos de la pregunta (sin palabras
    vacías) aparecen en el título o el texto del fragmento; la subcadena hace de
    lematización mínima ("poder adjudicador" casa con "poderes adjudicadores").
    Antes se sumaban las apariciones de cada término en el texto, sin título: un
    fragmento largo ganaba por repetir "las" o "del", y con un embedding de 64
    dimensiones por hash (casi todo colisiones) una pregunta sin relación con el
    corpus seguía devolviendo k fragmentos y una respuesta "según el documento"
    con citas que no la respaldaban. Un fragmento sin ningún término de la
    pregunta ya no se devuelve: sin fragmentos, la respuesta dice que no hay
    fundamento y no se cita nada. Las siglas de dos letras también son términos
    (ver _query_acronyms): se buscan como palabra completa y en mayúsculas.
    """
    qv=embed(q); docs=load_index()
    terms=_query_terms(q)
    acronyms=[re.compile(rf"\b{re.escape(a)}\b") for a in _query_acronyms(q)]
    scored=[]
    for d in docs:
        context=_chunk_context(d.get("title", ""), d["text"])
        haystack=context.lower()
        lex=sum(1 for t in terms if t in haystack)+sum(1 for a in acronyms if a.search(context))
        if lex == 0:
            continue
        scored.append((cosine(qv,d["embedding"])+0.05*lex,d))
    return [d|{"score":s} for s,d in sorted(scored, key=lambda x:x[0], reverse=True)[:k]]
