from app.index import embed, split_chunks, sha

def test_embed_dim():
    assert len(embed("contrato administrativo")) == 64

def test_split_and_hash():
    chunks=split_chunks("Artículo 1. Uno. Artículo 2. Dos.")
    assert len(chunks)==2
    assert len(sha(chunks[0]))==64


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
