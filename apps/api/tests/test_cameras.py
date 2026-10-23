from fg_api.models import Camera

CAMERAS = "/api/v1/cameras"
CAM = {"name": "Lobby", "location": "Entrance", "source": "rtsp://user:secret@10.0.0.5:554/stream"}


def test_camera_crud_hides_credentials(client, admin_headers, operator_headers):
    created = client.post(CAMERAS, headers=admin_headers, json=CAM)
    assert created.status_code == 201
    assert "secret" not in created.text and "user:" not in created.text
    assert created.json()["source_hint"] == "rtsp://10.0.0.5:554/stream"
    cid = created.json()["id"]

    listing = client.get(CAMERAS, headers=operator_headers)
    assert listing.status_code == 200 and len(listing.json()) == 1

    upd = client.patch(
        f"{CAMERAS}/{cid}", headers=admin_headers, json={"sensitivity": 8, "source": "0"}
    )
    assert upd.json()["sensitivity"] == 8
    assert upd.json()["source_hint"] == "0"
    assert client.delete(f"{CAMERAS}/{cid}", headers=admin_headers).status_code == 204
    assert client.get(f"{CAMERAS}/{cid}", headers=admin_headers).status_code == 404


def test_operator_cannot_modify_cameras(client, operator_headers):
    assert client.post(CAMERAS, headers=operator_headers, json=CAM).status_code == 403


def test_duplicate_name_and_validation(client, admin_headers):
    assert client.post(CAMERAS, headers=admin_headers, json=CAM).status_code == 201
    assert client.post(CAMERAS, headers=admin_headers, json=CAM).status_code == 409
    bad = client.post(CAMERAS, headers=admin_headers, json={**CAM, "name": "x", "sensitivity": 99})
    assert bad.status_code == 422


def test_source_is_encrypted_at_rest(client, admin_headers, db_factory):
    client.post(CAMERAS, headers=admin_headers, json=CAM)
    with db_factory() as db:
        stored = db.query(Camera).one().source_encrypted
    assert "secret" not in stored and "rtsp" not in stored
