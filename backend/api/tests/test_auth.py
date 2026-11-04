from conftest import PASSWORD, make_user
from fg_api.models import Role

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
ME = "/api/v1/auth/me"


def test_login_success_and_me(client, db_factory):
    make_user(db_factory, "a@example.com", Role.admin)
    res = client.post(LOGIN, json={"email": "A@Example.com", "password": PASSWORD})
    assert res.status_code == 200
    token = res.json()["access_token"]
    me = client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"
    assert "password_hash" not in me.json()


def test_login_wrong_password_and_unknown_user(client, db_factory):
    make_user(db_factory, "a@example.com")
    bad = client.post(LOGIN, json={"email": "a@example.com", "password": "nope"})
    unknown = client.post(LOGIN, json={"email": "x@example.com", "password": "nope"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()


def test_inactive_user_cannot_login(client, db_factory):
    make_user(db_factory, "off@example.com", active=False)
    res = client.post(LOGIN, json={"email": "off@example.com", "password": PASSWORD})
    assert res.status_code == 401


def test_requires_token(client):
    assert client.get(ME).status_code == 401
    junk = {"Authorization": "Bearer junk"}
    assert client.get("/api/v1/cameras", headers=junk).status_code == 401


def test_refresh_flow_and_token_type_separation(client, db_factory):
    make_user(db_factory, "a@example.com")
    pair = client.post(LOGIN, json={"email": "a@example.com", "password": PASSWORD}).json()
    ok = client.post(REFRESH, json={"refresh_token": pair["refresh_token"]})
    assert ok.status_code == 200
    # an access token must not work as a refresh token, nor vice versa
    assert client.post(REFRESH, json={"refresh_token": pair["access_token"]}).status_code == 401
    bearer = {"Authorization": f"Bearer {pair['refresh_token']}"}
    assert client.get(ME, headers=bearer).status_code == 401


def test_change_password(client, operator_headers):
    url = "/api/v1/auth/change-password"
    new = "a-brand-new-password"
    wrong = client.post(
        url, headers=operator_headers, json={"current_password": "wrong", "new_password": new}
    )
    assert wrong.status_code == 400
    ok = client.post(
        url, headers=operator_headers, json={"current_password": PASSWORD, "new_password": new}
    )
    assert ok.status_code == 204
    assert client.post(LOGIN, json={"email": "op@example.com", "password": new}).status_code == 200
