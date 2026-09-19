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
