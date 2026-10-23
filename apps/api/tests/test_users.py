from conftest import PASSWORD

USERS = "/api/v1/users"
NEW = {"email": "new@example.com", "full_name": "New", "password": PASSWORD}


def test_operator_cannot_manage_users(client, operator_headers):
    assert client.get(USERS, headers=operator_headers).status_code == 403
    assert client.post(USERS, headers=operator_headers, json=NEW).status_code == 403


def test_admin_user_crud(client, admin_headers):
    created = client.post(USERS, headers=admin_headers, json=NEW)
    assert created.status_code == 201
    assert created.json()["role"] == "operator"
    uid = created.json()["id"]
    assert client.post(USERS, headers=admin_headers, json=NEW).status_code == 409
    upd = client.patch(f"{USERS}/{uid}", headers=admin_headers, json={"is_active": False})
    assert upd.json()["is_active"] is False
    assert client.delete(f"{USERS}/{uid}", headers=admin_headers).status_code == 204
    assert client.patch(f"{USERS}/{uid}", headers=admin_headers, json={}).status_code == 404


def test_short_password_rejected(client, admin_headers):
    res = client.post(USERS, headers=admin_headers, json={**NEW, "password": "short"})
    assert res.status_code == 422


def test_cannot_remove_last_admin(client, admin_headers):
    me = client.get("/api/v1/auth/me", headers=admin_headers).json()
    url = f"{USERS}/{me['id']}"
    assert client.delete(url, headers=admin_headers).status_code == 409
    assert client.patch(url, headers=admin_headers, json={"role": "operator"}).status_code == 409
    assert client.patch(url, headers=admin_headers, json={"is_active": False}).status_code == 409
