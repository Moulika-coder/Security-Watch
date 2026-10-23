from fastapi.testclient import TestClient


def test_health(monkeypatch):
    monkeypatch.setenv("FG_SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("FG_WORKER_TOKEN", "test-worker-token")

    from fg_api.config import get_settings

    get_settings.cache_clear()
    from fg_api.main import create_app

    client = TestClient(create_app())
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
