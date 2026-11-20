from app.index import embed, sha, split_chunks


def test_embed_dim():
    assert len(embed("contrato administrativo")) == 64

def test_split_and_hash():
    chunks=split_chunks("Artículo 1. Uno. Artículo 2. Dos.")
    assert len(chunks)==2
    assert len(sha(chunks[0]))==64


def test_split_only_at_headings_not_at_cross_references():
    text=("Artículo 2. Ámbito. Conforme a la Disposición adicional primera, se aplica a todos. "
          "Artículo 2 bis. Excepciones. No se aplica. "
          "Disposición adicional trigésima primera. Régimen especial. "
          "Disposición derogatoria única. Derogación normativa. "
          "Disposición final primera. Entrada en vigor.")
    # Antes: "Artículo 2. Ámbito. Conforme a la" y el resto del artículo, sin
    # encabezado, pegado al 2 bis.
    assert split_chunks(text) == [
        "Artículo 2. Ámbito. Conforme a la Disposición adicional primera, se aplica a todos.",
        "Artículo 2 bis. Excepciones. No se aplica.",
        "Disposición adicional trigésima primera. Régimen especial.",
        "Disposición derogatoria única. Derogación normativa.",
        "Disposición final primera. Entrada en vigor.",
    ]


def test_split_at_provisions_without_ordinal_or_with_a_three_word_one():
    text=("Artículo 1. Objeto. Texto. "
          "Disposición adicional centésima vigésima primera. Régimen especial. "
          "Disposición derogatoria. Quedan derogadas las normas anteriores. "
          "Disposición final. Entrada en vigor.")
    # Con el ordinal obligatorio y de una o dos palabras, las tres disposiciones
    # quedaban pegadas al artículo 1 (cortar en cualquier "Disposición " sí las separaba).
    assert split_chunks(text) == [
        "Artículo 1. Objeto. Texto.",
        "Disposición adicional centésima vigésima primera. Régimen especial.",
        "Disposición derogatoria. Quedan derogadas las normas anteriores.",
        "Disposición final. Entrada en vigor.",
    ]


def test_split_at_sole_article():
    text=("Real Decreto por el que se aprueba el Reglamento. "
          "Artículo único. Aprobación del Reglamento. Se aprueba el Reglamento. "
          "Disposición final única. Entrada en vigor.")
    # Antes "Artículo único." no era encabezado y quedaba pegado al preámbulo.
    assert split_chunks(text) == [
        "Real Decreto por el que se aprueba el Reglamento.",
        "Artículo único. Aprobación del Reglamento. Se aprueba el Reglamento.",
        "Disposición final única. Entrada en vigor.",
    ]


def test_invalid_ingestion_cannot_erase_existing_index(tmp_path, monkeypatch):
    import pytest

    from app.index import ingest_folder
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    saved = tmp_path / "store/index/chunks.json"
    saved.parent.mkdir(parents=True)
    saved.write_text('[{"existing": true}]')
    with pytest.raises(FileNotFoundError):
        ingest_folder(str(tmp_path / "missing"))
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError):
        ingest_folder(str(empty))
    assert saved.read_text() == '[{"existing": true}]'


def test_ingest_uses_unique_temp_file_per_write(tmp_path, monkeypatch):
    import tempfile

    from app import index
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    names = []
    real = tempfile.NamedTemporaryFile

    def spy(*args, **kwargs):
        fh = real(*args, **kwargs)
        names.append(fh.name)
        return fh

    monkeypatch.setattr(index.tempfile, "NamedTemporaryFile", spy)
    index.ingest_folder("data/boe_samples")
    index.ingest_folder("data/boe_samples")
    assert len(names) == 2 and names[0] != names[1]
    idx = tmp_path / "store/index"
    assert [p.name for p in idx.iterdir()] == ["chunks.json"]


def test_prod_compose_forces_production_and_requires_api_key():
    from pathlib import Path
    compose = Path("docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "APP_ENV: production" in compose
    assert "${RAG_API_KEY:?" in compose


def test_failed_index_write_leaves_no_temp_file(tmp_path, monkeypatch):
    import pytest

    from app import index
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(index.json, "dumps", boom)
    with pytest.raises(OSError):
        index.ingest_folder("data/boe_samples")
    assert list((tmp_path / "store/index").iterdir()) == []


def test_file_swapped_for_external_symlink_after_check_is_rejected(tmp_path, monkeypatch):
    import json
    import os

    import pytest

    from app import index
    if not hasattr(os, "symlink"):
        pytest.skip("sin symlinks")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    root = tmp_path / "data"
    root.mkdir()
    doc = root / "a.json"
    doc.write_text(json.dumps({"boe_id": "x", "title": "t", "url": "u", "text": "Artículo 1. ok"}))
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"boe_id": "s", "title": "t", "url": "u", "text": "Artículo 1. secreto"}))
    real_open = os.open

    def swap_then_open(path, flags, *args, **kwargs):
        # Carrera: tras validar la ruta, el fichero pasa a ser un enlace externo.
        if str(path) == str(doc.resolve()):
            doc.unlink()
            doc.symlink_to(secret)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(index.os, "open", swap_then_open)
    with pytest.raises(ValueError):
        index.ingest_folder(str(root), allowed_root=root)
    assert not (tmp_path / "store/index/chunks.json").exists()


def test_ingest_rejects_json_without_required_fields(tmp_path, monkeypatch):
    import pytest

    from app.index import ingest_folder
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    src = tmp_path / "src"
    src.mkdir()
    (src / "bad.json").write_text('{"boe_id": "BOE-A-1", "text": "Artículo 1. x"}', encoding="utf-8")
    with pytest.raises(ValueError, match="boe_id, title, url y text"):
        ingest_folder(str(src))
    (src / "bad.json").write_text('["no es un objeto"]', encoding="utf-8")
    with pytest.raises(ValueError):
        ingest_folder(str(src))


def test_load_index_is_cached_until_reingest(tmp_path, monkeypatch):
    import json

    from app import index

    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    assert index.load_index() == []
    index.ingest_folder('data/boe_samples')
    reads = []
    real_loads = json.loads
    monkeypatch.setattr(index.json, 'loads', lambda s: reads.append(1) or real_loads(s))
    first = index.load_index()
    assert index.load_index() is first and len(reads) == 1

    src = tmp_path / 'src'
    src.mkdir()
    (src / 'one.json').write_text(json.dumps({'boe_id': 'BOE-A-1', 'title': 't', 'url': 'u', 'text': 'Artículo 1. Uno.'}), encoding='utf-8')
    monkeypatch.setattr(index.json, 'loads', real_loads)
    assert index.ingest_folder(str(src)) == 1
    assert [d['boe_id'] for d in index.load_index()] == ['BOE-A-1']


def test_retrieve_ranks_the_law_named_in_the_question_first(tmp_path, monkeypatch):
    from app.index import ingest_folder, retrieve

    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    ingest_folder("data/boe_samples")
    # La pregunta de ejemplo del README: antes la primera cita era el artículo 1
    # de la Ley 39/2015 (el fragmento no llevaba el título de su norma).
    top = retrieve("¿Qué regula el artículo 1 de la Ley 9/2017?", 5)[0]
    assert (top["boe_id"], top["chunk_id"]) == ("BOE-A-2017-12902", 0)
    top = retrieve("¿Qué regula el artículo 1 de la Ley 39/2015?", 5)[0]
    assert (top["boe_id"], top["chunk_id"]) == ("BOE-A-2015-10565", 0)
    # La subcadena hace de lematización mínima: singular contra plural.
    top = retrieve("¿Qué es un poder adjudicador?", 5)[0]
    assert (top["boe_id"], top["chunk_id"]) == ("BOE-A-2017-12902", 2)


def test_retrieve_drops_chunks_without_any_query_term(tmp_path, monkeypatch):
    from app.index import ingest_folder, retrieve

    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    ingest_folder("data/boe_samples")
    # Ninguno de los términos está en el corpus: antes salían k fragmentos (las
    # colisiones del hash y palabras como "las" o "del" daban puntuación).
    assert retrieve("receta de paella valenciana", 5) == []
    hits = retrieve("derechos de las personas ante la administración", 5)
    assert [(h["boe_id"], h["chunk_id"]) for h in hits] == [("BOE-A-2015-10565", 1)]


def test_retrieve_keeps_two_letter_acronyms_of_the_question(tmp_path, monkeypatch):
    import json

    from app.index import ingest_folder, retrieve

    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    src = tmp_path / "src"
    src.mkdir()
    text = ("Artículo 1. La UE es una unión de Estados europeos. "
            "Artículo 2. Cada Estado conserva su lengua oficial. "
            "Artículo 3. NORMAS DE APLICACIÓN. Se aplican los Tratados.")
    doc = {"boe_id": "DOC-UE", "title": "Tratado de ejemplo", "url": "https://example.test/ue", "text": text}
    (src / "ue.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert ingest_folder(str(src)) == 3
    # "qué" es palabra vacía y "es", "la" y "UE" se descartaban por longitud: sin
    # ningún término, no se devolvía ni el artículo que responde a la pregunta.
    hits = retrieve("¿Qué es la UE?", 5)
    # Solo el artículo 1: "ue" dentro de "lengua" no es la sigla.
    assert [(h["boe_id"], h["chunk_id"]) for h in hits] == [("DOC-UE", 0)]
    # Una sigla que no está en el corpus sigue sin respaldo, y sin citas.
    assert retrieve("¿Qué es la IA?", 5) == []
    assert retrieve("¿Qué es el RD?", 5) == []
    # Con toda la pregunta en mayúsculas, "EL" o "DE" no son siglas: no deben
    # casar con el "DE" del encabezado del artículo 3.
    assert retrieve("¿CUÁNTO CUESTA EL BILLETE DE AVIÓN?", 5) == []


def test_ask_without_supporting_chunks_cites_nothing(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.index import ingest_folder
    from app.main import app

    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("RAG_API_KEY", raising=False)
    monkeypatch.delenv("MCP_BOE_URL", raising=False)
    ingest_folder("data/boe_samples")
    body = TestClient(app).post("/ask", json={"q": "receta de paella valenciana"}).json()
    assert body["citations"] == []
    assert body["answer"].startswith("No hay documentos")


def test_ingest_script_runs_as_a_plain_script(tmp_path):
    import os
    import subprocess
    import sys

    # `make ingest` ejecuta `python scripts/ingest_boe.py`: sys.path[0] es scripts/
    # y `import app` fallaba (ModuleNotFoundError) aunque el cwd fuera la raíz.
    env = {**os.environ, "STORAGE_DIR": str(tmp_path), "PYTHONPATH": ""}
    res = subprocess.run(
        [sys.executable, "scripts/ingest_boe.py", "data/boe_samples"],
        capture_output=True, text=True, env=env, timeout=60, check=False,
    )
    assert res.returncode == 0, res.stderr
    assert "indexed_chunks" in res.stdout
    assert (tmp_path / "index/chunks.json").exists()
