import pytest
from fastapi.testclient import TestClient
from fg_api.core.config import get_settings
from fg_api.main import create_app


@pytest.fixture
def web_client(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path.parent / "secret.txt").write_text("outside")
    monkeypatch.setattr(get_settings(), "web_dist", tmp_path)
    return TestClient(create_app())


def test_deep_links_get_the_app_shell(web_client):
    for path in ("/", "/incidents/3", "/settings"):
        res = web_client.get(path)
        assert res.status_code == 200 and "id=root" in res.text


def test_assets_are_served(web_client):
    assert web_client.get("/assets/app.js").text == "console.log(1)"


def test_api_paths_are_not_swallowed_by_the_app_shell(web_client):
    assert web_client.get("/api/v1/health").json()["status"] == "ok"
    assert web_client.get("/api/v1/nope").status_code == 404


def test_cannot_read_files_outside_the_web_folder(web_client):
    res = web_client.get("/%2e%2e/secret.txt")
    assert "outside" not in res.text


def test_no_frontend_build_means_no_catch_all(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "web_dist", tmp_path / "missing")
    assert TestClient(create_app()).get("/incidents/3").status_code == 404
