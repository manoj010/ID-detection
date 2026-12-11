"""Stage 3, step 1: the photo on the document."""

import numpy as np

from app.db import session_factory
from app.models import Check
from app.services.faces import from_blob
from tests.conftest import CLIENT, fake_face, upload_check


def _codes(body):
    return [i["code"] for i in body["rules"]["face"]["issues"]]


def test_photo_found_stores_embedding_and_crop(client, engines):
    body = upload_check(client, doc_type="national_id_front").json()
    face = body["rules"]["face"]
    assert face["status"] == "found" and face["faces_found"] == 1
    assert face["photo"]["width"] == 40 and face["ghost"] is None
    assert body["verdict"] == "likely_real"

    crop = client.get(body["face_url"], headers=CLIENT)
    assert crop.status_code == 200 and crop.headers["content-type"] == "image/jpeg"

    with session_factory()() as db:
        emb = from_blob(db.get(Check, body["id"]).face_embedding)
    assert emb.shape == (512,)
    assert abs(float(np.linalg.norm(emb)) - 1) < 1e-4


def test_no_face_on_photo_side_is_a_note_only(client, engines):
    engines.face.faces = []
    body = upload_check(client, doc_type="citizenship_front").json()
    assert body["rules"]["face"]["status"] == "not_found"
    assert _codes(body) == ["face_not_found"]
    assert "face_not_found" in body["notes"]
    assert body["flagged"] is False
    assert body["face_url"] is None
    assert client.get(f"/v1/checks/{body['id']}/face", headers=CLIENT).status_code == 404


def test_no_face_on_back_side_is_expected(client, engines):
    engines.face.faces = []
    body = upload_check(client, doc_type="citizenship_back").json()
    assert body["rules"]["face"]["expects_photo"] is False
    assert _codes(body) == []


def test_matching_ghost_photo_passes(client, engines):
    main = fake_face(seed=7)
    ghost = fake_face(bbox=(52, 20, 62, 32), seed=7)
    engines.face.faces = [ghost, main]  # order does not matter: largest is the photo
    body = upload_check(client, doc_type="national_id_front").json()
    g = body["rules"]["face"]["ghost"]
    assert g["match"] is True and g["checked"] is True and g["similarity"] > 0.99
    assert body["rules"]["face"]["photo"]["width"] == 40
    assert body["verdict"] == "likely_real"


def test_ghost_photo_mismatch_flags_for_review(client, engines):
    engines.face.faces = [fake_face(seed=1), fake_face(bbox=(52, 20, 62, 32), seed=2)]
    body = upload_check(client, doc_type="passport").json()
    assert body["rules"]["face"]["ghost"]["match"] is False
    assert "ghost_photo_mismatch" in body["flag_reasons"]
    assert body["verdict"] == "inconclusive" and body["flagged"] is True


def test_second_face_not_judged_on_types_without_ghost(client, engines):
    engines.face.faces = [fake_face(seed=1), fake_face(bbox=(52, 20, 62, 32), seed=2)]
    body = upload_check(client, doc_type="citizenship_front").json()
    assert body["rules"]["face"]["ghost"]["checked"] is False
    assert body["flagged"] is False


def test_small_photo_is_a_note(client, engines):
    engines.face.faces = [fake_face(bbox=(10, 10, 30, 30))]
    body = upload_check(client, doc_type="passport").json()
    assert _codes(body) == ["face_too_small"]
    assert body["flagged"] is False


def test_face_engine_failure_never_blocks(client, engines):
    engines.face.error = "model missing"
    body = upload_check(client, doc_type="passport").json()
    assert body["rules"]["face"]["status"] == "unavailable"
    assert "face_unavailable" in body["notes"]
    assert body["verdict"] == "likely_real"


def test_delete_removes_face_crop(client, engines):
    from app import storage
    body = upload_check(client, doc_type="passport").json()
    with session_factory()() as db:
        crop = db.get(Check, body["id"]).face_crop_path
    assert storage.absolute(crop).exists()
    assert client.delete(f"/v1/checks/{body['id']}", headers=CLIENT).status_code == 200
    assert not storage.absolute(crop).exists()


def test_health_reports_face_engine(client, engines):
    assert client.get("/health").json()["face"]["loaded"] is True


def test_face_progress_step_includes_boxes_and_score():
    from app.models import Check
    from app.services.checks import step_result

    check = Check(id="chk-1", width=200, height=100)
    face_out = {
        "status": "found",
        "faces_found": 2,
        "photo": {"bbox": [100.0, 20.0, 150.0, 70.0], "score": 0.94, "width": 50},
        "ghost": {"bbox": [20.0, 60.0, 40.0, 80.0], "score": 0.88, "width": 20, "similarity": 0.91, "match": True},
    }
    res = step_result("face", (face_out, b"emb", "faces/x.jpg"), 320, check)
    assert res["status"] == "found"
    assert res["faces_found"] == 2
    assert res["score"] == 0.94
    assert res["box"] == [50.0, 20.0, 25.0, 50.0]
    assert res["ghost_box"] == [10.0, 60.0, 10.0, 20.0]
    assert res["ghost_match"] is True
