from fastapi.testclient import TestClient
from app.main import app
from app.index import ingest_folder

def test_healthz():
    c=TestClient(app)
    assert c.get('/healthz').json()['status']=='ok'

def test_ingest_folder(tmp_path, monkeypatch):
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    assert ingest_folder('data/boe_samples') >= 2
