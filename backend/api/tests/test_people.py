import base64

import cv2
import numpy as np
import pytest
from fg_api.core.config import get_settings
from fg_api.models import FaceEmbedding
from fg_api.routers import people
from fg_api.services import face_service
from fg_worker.vision.faces import DetectedFace

PEOPLE = "/api/v1/people"
WORKER_FACES = "/api/v1/worker/faces"
WORKER = {"X-Worker-Token": "test-worker-token"}


def face(size=120.0, score=0.95) -> DetectedFace:
    return DetectedFace(np.zeros(15), 10.0, 10.0, size, size, score)


class FakeEngine:
    """Scenario is chosen by the image's blue value; identity by its green value."""

    def detect(self, image):
        blue = int(image[0, 0, 0])
        return {
            10: [face()],
            20: [],
            30: [face(), face()],
            40: [face(size=30)],
            50: [face(score=0.5)],
        }[blue]

    def embed(self, image, detected):
        vector = np.zeros(128, dtype=np.float32)
        vector[int(image[0, 0, 1])] = 1.0
        return vector


def photo(blue: int, green: int = 0) -> tuple[str, tuple[str, bytes, str]]:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    image[:, :, 0], image[:, :, 1] = blue, green
    ok, png = cv2.imencode(".png", image)
    assert ok
    return "photos", (f"p{blue}-{green}.png", png.tobytes(), "image/png")


GOOD, NO_FACE, TWO_FACES, TINY, BLURRY = 10, 20, 30, 40, 50


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


@pytest.fixture
def client_with_engine(client):
    client.app.dependency_overrides[people.get_engine] = FakeEngine
    return client


def add_person(client, headers, name="Asha", consent=True) -> int:
    res = client.post(PEOPLE, headers=headers, json={"name": name, "consent": consent})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def enroll(client, headers, person_id, *photos):
    return client.post(f"{PEOPLE}/{person_id}/faces", headers=headers, files=list(photos))


def test_operators_can_list_but_not_manage(client_with_engine, admin_headers, operator_headers):
    add_person(client_with_engine, admin_headers)
    assert len(client_with_engine.get(PEOPLE, headers=operator_headers).json()) == 1
    assert (
        client_with_engine.post(PEOPLE, headers=operator_headers, json={"name": "X"}).status_code
        == 403
    )
    assert enroll(client_with_engine, operator_headers, 1, photo(GOOD)).status_code == 403
    assert client_with_engine.get(PEOPLE).status_code == 401


def test_duplicate_name_rejected(client_with_engine, admin_headers):
    add_person(client_with_engine, admin_headers)
    res = client_with_engine.post(PEOPLE, headers=admin_headers, json={"name": "Asha"})
    assert res.status_code == 409


def test_enrollment_requires_recorded_consent(client_with_engine, admin_headers):
    pid = add_person(client_with_engine, admin_headers, consent=False)
    assert enroll(client_with_engine, admin_headers, pid, photo(GOOD)).status_code == 409
    granted = client_with_engine.patch(
        f"{PEOPLE}/{pid}", headers=admin_headers, json={"consent": True}
    )
    assert granted.json()["consent"] is True and granted.json()["consent_at"]
    assert enroll(client_with_engine, admin_headers, pid, photo(GOOD)).json()["accepted"] == 1


def test_enrollment_accepts_good_photos_and_explains_rejections(client_with_engine, admin_headers):
    pid = add_person(client_with_engine, admin_headers)
    photos = [photo(GOOD, 1), photo(GOOD, 2), photo(NO_FACE)]
    photos += [photo(TWO_FACES), photo(TINY), photo(BLURRY)]
    res = enroll(client_with_engine, admin_headers, pid, *photos)
    body = res.json()
    assert body["accepted"] == 2 and body["sample_count"] == 2
    reasons = {r["filename"]: r["reason"] for r in body["rejected"]}
    assert reasons["p20-0.png"] == "No face found"
    assert reasons["p30-0.png"] == "More than one face in the photo"
    assert "too small" in reasons["p40-0.png"]
    assert reasons["p50-0.png"] == "Face not clear enough"
    assert client_with_engine.get(PEOPLE, headers=admin_headers).json()[0]["sample_count"] == 2


def test_non_image_upload_is_rejected_not_crashing(client_with_engine, admin_headers):
    pid = add_person(client_with_engine, admin_headers)
    junk = ("photos", ("x.png", b"not an image", "image/png"))
    body = enroll(client_with_engine, admin_headers, pid, junk).json()
    assert body["accepted"] == 0 and body["rejected"][0]["reason"] == "Not a readable image"


def test_too_many_photos_and_sample_cap(client_with_engine, admin_headers):
    pid = add_person(client_with_engine, admin_headers)
    eleven = [photo(GOOD, i) for i in range(11)]
    assert enroll(client_with_engine, admin_headers, pid, *eleven).status_code == 422
    for batch in range(2):
        batch_photos = [photo(GOOD, batch * 10 + i) for i in range(10)]
        enroll(client_with_engine, admin_headers, pid, *batch_photos)
    over = enroll(client_with_engine, admin_headers, pid, photo(GOOD, 99)).json()
    assert over["accepted"] == 0 and over["rejected"][0]["reason"] == "Sample limit reached"
    assert over["sample_count"] == face_service.MAX_SAMPLES_PER_PERSON


def test_photos_are_never_written_to_disk_and_embeddings_are_encrypted(
    client_with_engine, admin_headers, db_factory, tmp_path
):
    pid = add_person(client_with_engine, admin_headers)
    enroll(client_with_engine, admin_headers, pid, photo(GOOD, 7))
    assert list(tmp_path.rglob("*.png")) == [] and list(tmp_path.rglob("*.jpg")) == []
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    with db_factory() as db:
        stored = db.query(FaceEmbedding).one().embedding_encrypted
        raw = face_service.unpack_embedding(stored)
    assert raw.shape == (128,) and raw[7] == 1.0
    plain = base64.b64encode(raw.tobytes()).decode()
    assert plain[:40] not in stored  # the vector is not stored in the clear


def test_worker_gallery_only_has_consenting_enrolled_people(client_with_engine, admin_headers):
    asha = add_person(client_with_engine, admin_headers, "Asha")
    add_person(client_with_engine, admin_headers, "No samples")
    ravi = add_person(client_with_engine, admin_headers, "Ravi")
    enroll(client_with_engine, admin_headers, asha, photo(GOOD, 1))
    enroll(client_with_engine, admin_headers, ravi, photo(GOOD, 2))

    assert client_with_engine.get(WORKER_FACES).status_code == 401
    assert client_with_engine.get(WORKER_FACES, headers=admin_headers).status_code == 401
    gallery = client_with_engine.get(WORKER_FACES, headers=WORKER).json()
    assert sorted(p["name"] for p in gallery["people"]) == ["Asha", "Ravi"]
    assert gallery["threshold"] == 0.363
    assert len(gallery["people"][0]["embeddings"][0]) == 128

    client_with_engine.patch(f"{PEOPLE}/{ravi}", headers=admin_headers, json={"consent": False})
    gallery = client_with_engine.get(WORKER_FACES, headers=WORKER).json()
    assert [p["name"] for p in gallery["people"]] == ["Asha"]


def test_withdrawing_consent_erases_face_data(client_with_engine, admin_headers, db_factory):
    pid = add_person(client_with_engine, admin_headers)
    enroll(client_with_engine, admin_headers, pid, photo(GOOD, 1), photo(GOOD, 2))
    res = client_with_engine.patch(
        f"{PEOPLE}/{pid}", headers=admin_headers, json={"consent": False}
    )
    assert res.json()["sample_count"] == 0 and res.json()["consent_at"] is None
    with db_factory() as db:
        assert db.query(FaceEmbedding).count() == 0


def test_clear_faces_keeps_the_person(client_with_engine, admin_headers):
    pid = add_person(client_with_engine, admin_headers)
    enroll(client_with_engine, admin_headers, pid, photo(GOOD, 1))
    assert (
        client_with_engine.delete(f"{PEOPLE}/{pid}/faces", headers=admin_headers).status_code == 204
    )
    assert client_with_engine.get(PEOPLE, headers=admin_headers).json()[0]["sample_count"] == 0


def test_deleting_a_person_erases_faces_and_unnames_old_incidents(
    client_with_engine, admin_headers, db_factory
):
    client = client_with_engine
    cam = client.post("/api/v1/cameras", headers=admin_headers, json={"name": "C", "source": "0"})
    pid = add_person(client, admin_headers)
    enroll(client, admin_headers, pid, photo(GOOD, 1))
    reported = client.post(
        "/api/v1/worker/incidents",
        headers=WORKER,
        data={"camera_id": cam.json()["id"], "person_id": pid},
    )
    assert reported.json()["person_name"] == "Asha" and reported.json()["person_id"] == pid

    assert client.delete(f"{PEOPLE}/{pid}", headers=admin_headers).status_code == 204
    with db_factory() as db:
        assert db.query(FaceEmbedding).count() == 0
    kept = client.get(f"/api/v1/incidents/{reported.json()['id']}", headers=admin_headers).json()
    assert kept["person_name"] is None and kept["person_id"] is None
    assert client.delete(f"{PEOPLE}/{pid}", headers=admin_headers).status_code == 404


def test_incident_with_unknown_person_id_is_unnamed(client_with_engine, admin_headers):
    client = client_with_engine
    cam = client.post("/api/v1/cameras", headers=admin_headers, json={"name": "C", "source": "0"})
    res = client.post(
        "/api/v1/worker/incidents",
        headers=WORKER,
        data={"camera_id": cam.json()["id"], "person_id": 4242},
    )
    assert res.status_code == 201 and res.json()["person_name"] is None
