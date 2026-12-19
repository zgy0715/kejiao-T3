import pytest

import app
from kg_pipeline.config import VERSION, Settings
from kg_pipeline.workspace import initialize


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "WEB_DIST", tmp_path / "dist")
    return app.create_app(Settings(tmp_path / "data")).test_client()


def test_health_reports_readiness_without_writing_or_exposing_paths(client, tmp_path):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json == {"status": "ok", "version": VERSION, "data_ready": False}
    assert response.cache_control.no_store
    assert not (tmp_path / "data").exists()
    initialize(tmp_path / "data")
    assert client.get("/api/health").json["data_ready"] is True


@pytest.mark.parametrize(("method", "url", "status"), [
    ("GET", "/api/unknown", 404), ("POST", "/api/build", 404),
    ("POST", "/api/health", 405), ("GET", "/.env.local", 404),
    ("GET", "/assets/../../.env.local", 404),
])
def test_rejected_requests_are_json(client, method, url, status):
    response = client.open(url, method=method)
    assert response.status_code == status
    assert response.json["code"] == f"HTTP_{status}"
    assert response.json["error"]


def test_serves_only_compiled_page_and_assets(client):
    assert client.get("/").status_code == 503
    (app.WEB_DIST / "assets").mkdir(parents=True)
    (app.WEB_DIST / "index.html").write_text("<main>test</main>", encoding="utf-8")
    (app.WEB_DIST / "assets/app.js").write_text("ok", encoding="utf-8")
    with client.get("/") as page, client.get("/assets/app.js") as asset:
        assert page.data == b"<main>test</main>"
        assert asset.data == b"ok"
    assert client.get("/api/missing").status_code == 404
