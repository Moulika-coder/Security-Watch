import os

os.environ.setdefault("FG_SECRET_KEY", "test-secret-key-for-pytest-only-0123456789")
os.environ.setdefault("FG_WORKER_TOKEN", "test-worker-token")
os.environ.setdefault("FG_ENV", "test")

import pytest
from fastapi.testclient import TestClient
from fg_api.core.db import Base, enable_sqlite_foreign_keys, get_db, get_session_factory
from fg_api.core.ratelimit import login_throttle
from fg_api.core.security import hash_password
from fg_api.main import create_app
from fg_api.models import Role, User
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _reset_login_throttle():
    login_throttle.clear()
    yield
    login_throttle.clear()


@pytest.fixture
def db_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    enable_sqlite_foreign_keys(engine)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def client(db_factory):
    app = create_app()

    def _get_db():
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_session_factory] = lambda: db_factory
    return TestClient(app)


def make_user(db_factory, email: str, role: Role = Role.operator, active: bool = True) -> User:
    with db_factory() as db:
        user = User(
            email=email,
            full_name=email.split("@")[0],
            password_hash=hash_password(PASSWORD),
            role=role,
            is_active=active,
        )
        db.add(user)
        db.commit()
        return user


def login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture
def admin_headers(client, db_factory):
    make_user(db_factory, "admin@example.com", Role.admin)
    return login(client, "admin@example.com")


@pytest.fixture
def operator_headers(client, db_factory):
    make_user(db_factory, "op@example.com", Role.operator)
    return login(client, "op@example.com")
