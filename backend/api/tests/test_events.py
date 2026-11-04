import pytest
from conftest import PASSWORD, make_user
from fg_api.core.config import get_settings
from fg_api.models import Role
from fg_api.services.realtime import EventHub
from starlette.websockets import WebSocketDisconnect

WS = "/api/v1/ws/events"
WORKER = {"X-Worker-Token": "test-worker-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"3" * 16


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


def access_token(client, email="admin@example.com") -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    return res.json()["access_token"]


def report(client, camera_id):
    return client.post(
        "/api/v1/worker/incidents",
        headers=WORKER,
        data={"camera_id": camera_id},
        files={"snapshot": ("s.jpg", JPEG, "image/jpeg")},
    )


def test_socket_rejects_bad_or_missing_token(client, admin_headers):
    for first_message in ({"token": "junk"}, {"nope": 1}, {"token": 123}):
        with client.websocket_connect(WS) as ws:
            ws.send_json(first_message)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1008


def test_socket_rejects_refresh_tokens_and_deactivated_users(client, db_factory):
    make_user(db_factory, "off@example.com", Role.operator)
    login = client.post(
        "/api/v1/auth/login", json={"email": "off@example.com", "password": PASSWORD}
    )
    with client.websocket_connect(WS) as ws:
        ws.send_json({"token": login.json()["refresh_token"]})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    from fg_api.models import User

    with db_factory() as db:
        db.query(User).filter_by(email="off@example.com").one().is_active = False
        db.commit()
    with client.websocket_connect(WS) as ws:
        ws.send_json({"token": login.json()["access_token"]})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_connected_client_sees_new_and_updated_incidents(client, admin_headers):
    camera_id = client.post(
        "/api/v1/cameras", headers=admin_headers, json={"name": "Hall", "source": "0"}
    ).json()["id"]
    with client.websocket_connect(WS) as ws:
        ws.send_json({"token": access_token(client)})
        assert ws.receive_json() == {"type": "ready"}

        incident_id = report(client, camera_id).json()["id"]
        created = ws.receive_json()
        assert created["type"] == "incident_created"
        assert created["incident"]["id"] == incident_id
        assert created["incident"]["status"] == "open"
        assert created["incident"]["camera_name"] == "Hall"

        client.post(f"/api/v1/incidents/{incident_id}/acknowledge", headers=admin_headers)
        updated = ws.receive_json()
        assert updated["type"] == "incident_updated"
        assert updated["incident"]["status"] == "acknowledged"


def test_each_connected_client_gets_the_event(client, admin_headers):
    camera_id = client.post(
        "/api/v1/cameras", headers=admin_headers, json={"name": "Hall", "source": "0"}
    ).json()["id"]
    token = access_token(client)
    with client.websocket_connect(WS) as one, client.websocket_connect(WS) as two:
        for ws in (one, two):
            ws.send_json({"token": token})
            assert ws.receive_json() == {"type": "ready"}
        report(client, camera_id)
        assert one.receive_json()["type"] == "incident_created"
        assert two.receive_json()["type"] == "incident_created"


def test_publishing_without_subscribers_is_harmless():
    EventHub().publish({"type": "x"})


@pytest.mark.anyio
async def test_slow_subscriber_drops_events_instead_of_blocking():
    import asyncio

    hub = EventHub()
    queue = hub.subscribe()
    for i in range(150):  # queue holds 100
        hub.publish({"n": i})
    await asyncio.sleep(0.05)
    assert queue.qsize() == 100
    hub.unsubscribe(queue)
