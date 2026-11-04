from fg_api import cli
from fg_api.models import Camera, User


def run_demo(monkeypatch, db_factory, capsys) -> dict[str, str]:
    monkeypatch.setattr(cli, "get_engine", lambda: db_factory.kw["bind"])
    cli.demo_setup()
    lines = capsys.readouterr().out.splitlines()
    return dict(line.split("=", 1) for line in lines)


def test_demo_setup_creates_admin_and_camera_once(monkeypatch, db_factory, capsys):
    first = run_demo(monkeypatch, db_factory, capsys)
    assert first["LOGIN_EMAIL"] == cli.DEMO_EMAIL and len(first["LOGIN_PASSWORD"]) >= 10
    assert first["CAMERA_ID"] == "1"

    second = run_demo(monkeypatch, db_factory, capsys)
    assert second == {"CAMERA_ID": "1"}  # nothing new created, no second password shown
    with db_factory() as db:
        assert db.query(User).count() == 1 and db.query(Camera).count() == 1


def test_demo_setup_leaves_existing_users_alone(monkeypatch, db_factory, capsys):
    monkeypatch.setattr(cli, "get_engine", lambda: db_factory.kw["bind"])
    cli.create_admin("boss@example.com", "Boss", "long-enough-password")
    out = run_demo(monkeypatch, db_factory, capsys)
    assert "LOGIN_EMAIL" not in out
    with db_factory() as db:
        assert db.query(User).count() == 1
