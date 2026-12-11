"""Selfie links: liveness, selfie against ID, and what a link can and cannot do."""

from datetime import timedelta

import numpy as np
import pytest

from app.db import session_factory
from app.engines.face import DetectedFace
from app.models import Check, SelfieSession, utcnow
from app.services import selfie, worker
from tests.conftest import fake_face, png
from tests.test_ownership import as_admin, as_user, two_users  # noqa: F401  (fixture)
from tests.test_users import signed_out  # noqa: F401  (fixture)

FRONT, TURNED, ID = (401, 400), (402, 400), (403, 400)  # the picture's size says which frame it is


def face(seed=1, turn=0.0, size=200, kps=True):
    """A face whose nose is `turn` eye distances from the middle of the eyes."""
    points = np.array([[150, 180], [250, 180], [200 + 100 * turn, 230], [165, 280], [235, 280]], dtype=float)
    return DetectedFace((100, 100, 100 + size, 100 + size), 0.95, fake_face(seed=seed).embedding, points if kps else None)


class Faces:
    def __init__(self):
        self.by_width = {FRONT[0]: [face()], TURNED[0]: [face(turn=0.4)], ID[0]: [face(size=100)]}

    def detect(self, image):
        return self.by_width[image.width]

    def status(self):
        return {"loaded": True, "model": "fake", "models_dir": "x", "error": None}


class Liveness:
    value = 0.99

    def score(self, image, bbox):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


@pytest.fixture
def eyes(engines):
    engines.face, engines.liveness = Faces(), Liveness()
    return engines


def link(client, mode="selfie", **body):
    res = client.post("/v1/selfie/sessions", json={"mode": mode, **body})
    assert res.status_code == 201, res.text
    out = res.json()
    return out["session_id"], out["capture_url"].rsplit("/", 1)[1]


def send(client, engines, token, id_image=False):
    # the page is told which way to turn; the fake turned face follows it unless a test changed it
    challenge = client.get(f"/v1/capture/{token}").json().get("challenge", "left")
    if engines.face.by_width[TURNED[0]][0].kps[2][0] == 240 and challenge == "right":
        engines.face.by_width[TURNED[0]] = [face(turn=-0.4)]
    files = {"front": ("f.png", png((1, 2, 3), FRONT), "image/png"),
             "turned": ("t.png", png((4, 5, 6), TURNED), "image/png")}
    if id_image:
        files["id_image"] = ("id.png", png((7, 8, 9), ID), "image/png")
    res = client.post(f"/v1/capture/{token}", files=files)
    worker.wait_idle()
    return res


def result(client, session_id):
    return client.get(f"/v1/selfie/sessions/{session_id}").json()


def test_live_selfie_passes(client, eyes):
    sid, token = link(client, external_ref="cust-1")
    assert send(client, eyes, token).status_code == 202
    out = result(client, sid)
    assert (out["status"], out["outcome"], out["liveness"]["status"]) == ("done", "passed", "live")
    check = client.get(f"/v1/checks/{out['selfie_check_id']}").json()
    assert check["doc_type"] == "selfie" and check["external_ref"] == "cust-1" and check["verdict"] == "likely_real"
    assert client.get(f"/v1/capture/{token}/status").json() == {"status": "done"}  # no scores for the person


@pytest.mark.parametrize("value, reason, status", [
    (0.2, "spoof_suspected", "suspect"),
    (RuntimeError("no model"), "spoof_not_checked", "not_checked"),  # never counts as live
])
def test_spoof_or_no_model_goes_to_review(client, eyes, value, reason, status):
    eyes.liveness.value = value
    sid, token = link(client)
    assert send(client, eyes, token).status_code == 202
    out = result(client, sid)
    assert out["outcome"] == "review" and out["liveness"]["status"] == status
    check = client.get(f"/v1/checks/{out['selfie_check_id']}").json()
    assert check["flagged"] and reason in check["flag_reasons"]


def test_head_not_turned_is_asked_again_then_gives_up(client, eyes):
    eyes.face.by_width[TURNED[0]] = [face(turn=0.0)]
    sid, token = link(client)
    for left in (2, 1, 0):
        res = send(client, eyes, token)
        assert res.status_code == 422
        assert (res.json()["detail"]["code"], res.json()["detail"]["attempts_left"]) == ("not_turned", left)
    assert send(client, eyes, token).status_code == 410
    assert (result(client, sid)["status"], result(client, sid)["outcome"]) == ("failed", "review")


def test_two_people_in_the_picture_are_asked_again(client, eyes):
    eyes.face.by_width[FRONT[0]] = [face(), face(seed=2)]
    _, token = link(client)
    assert send(client, eyes, token).json()["detail"]["code"] == "several_faces"
    assert client.get(f"/v1/capture/{token}").json()["status"] == "pending"


def test_verify_compares_the_selfie_with_the_id(client, eyes):
    sid, token = link(client, "verify")
    assert client.get(f"/v1/capture/{token}").json()["needs_id"] is True
    assert send(client, eyes, token).status_code == 422  # the ID is missing
    assert send(client, eyes, token, id_image=True).status_code == 202
    out = result(client, sid)
    assert out["match"]["status"] == "match" and out["id_check_id"]
    assert client.get(f"/v1/checks/{out['id_check_id']}").json()["external_ref"] == out["external_ref"]


def test_verify_flags_a_different_person(client, eyes):
    eyes.face.by_width[ID[0]] = [face(seed=9, size=100)]
    sid, token = link(client, "verify")
    send(client, eyes, token, id_image=True)
    out = result(client, sid)
    assert out["outcome"] == "review" and out["match"]["status"] == "different"
    check = client.get(f"/v1/checks/{out['selfie_check_id']}").json()
    assert "selfie_id_mismatch" in check["flag_reasons"]


def test_verify_against_an_earlier_check(client, eyes):
    earlier = client.post("/v1/checks", files={"image": ("id.png", png((7, 8, 9), ID), "image/png")}).json()
    sid, token = link(client, "verify", id_check_id=earlier["id"])
    assert client.get(f"/v1/capture/{token}").json()["needs_id"] is False
    send(client, eyes, token)
    out = result(client, sid)
    assert out["id_check_id"] == earlier["id"] and out["match"]["status"] == "match"
    listed = client.get(f"/v1/selfie/sessions?id_check_id={earlier['id']}").json()["items"]
    assert [s["session_id"] for s in listed] == [sid]


def test_a_selfie_taken_first_is_matched_with_the_id_later(client, eyes):
    sid, token = link(client, external_ref="cust-9")
    send(client, eyes, token)
    document = client.post("/v1/checks", files={"image": ("id.png", png((7, 8, 9), ID), "image/png")}).json()
    res = client.post(f"/v1/selfie/sessions/{sid}/compare", json={"id_check_id": document["id"]})
    assert res.status_code == 200
    worker.wait_idle()
    out = result(client, sid)
    assert (out["mode"], out["match"]["status"], out["id_check_id"]) == ("verify", "match", document["id"])
    assert client.get(f"/v1/checks/{document['id']}").json()["external_ref"] == "cust-9"
    again = client.post(f"/v1/selfie/sessions/{sid}/compare", json={"id_check_id": document["id"]})
    assert again.status_code == 409


def test_selfies_are_reviewed_apart_from_documents_and_not_trained_on(client, eyes):
    sid, token = link(client)
    send(client, eyes, token)
    selfie_id = result(client, sid)["selfie_check_id"]
    document = client.post("/v1/checks", files={"image": ("id.png", png((7, 8, 9), ID), "image/png")}).json()
    ids = lambda kind: [c["id"] for c in client.get(f"/v1/checks?kind={kind}").json()["items"]]  # noqa: E731
    assert (ids("selfie"), ids("document")) == ([selfie_id], [document["id"]])
    saved = client.post(f"/v1/checks/{selfie_id}/review", json={"label": "fake", "doc_type": "selfie"}).json()
    assert saved["review"]["label"] == "fake" and saved["review"]["training_sample_id"] is None
    assert client.get("/v1/training/samples").json()["items"] == []


def test_a_link_works_once_and_expires(client, eyes):
    _, token = link(client)
    assert send(client, eyes, token).status_code == 202
    assert send(client, eyes, token).status_code == 410
    sid, token = link(client)
    with session_factory()() as db:
        db.get(SelfieSession, sid).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert send(client, eyes, token).status_code == 410
    assert result(client, sid)["status"] == "expired"
    assert client.get("/v1/capture/wrong").status_code == 404


def test_callback_and_deletion(client, eyes, monkeypatch):
    sent = []
    monkeypatch.setattr(worker, "send_callback", lambda url, body, **kw: sent.append((kw.get("event"), body)) or "delivered 200")
    sid, token = link(client, callback_url="https://example.com/hook", return_url="https://example.com/done?a=1")
    res = send(client, eyes, token)
    assert res.json()["return_url"] == f"https://example.com/done?a=1&session_id={sid}"
    assert [(e, b["outcome"]) for e, b in sent] == [("selfie.completed", "passed")]
    check = result(client, sid)["selfie_check_id"]
    assert client.delete(f"/v1/checks/{check}").status_code == 200
    assert client.get(f"/v1/selfie/sessions/{sid}").status_code == 404
    with session_factory()() as db:
        assert db.get(Check, check) is None


def test_link_needs_no_login_but_making_one_does(signed_out, eyes):  # noqa: F811
    client = signed_out
    assert client.post("/v1/selfie/sessions", json={"mode": "selfie"}).status_code == 401
    assert client.get("/v1/capture/nonsense").status_code == 404
    assert 'src="/capture.js"' in client.get("/capture/anything").text


def test_head_turn_sign():
    assert selfie.head_turn(face(turn=0.3)) == pytest.approx(0.3)
    assert selfie.head_turn(face(kps=False)) is None


def test_only_users_the_superadmin_allows_have_the_module(two_users, eyes):  # noqa: F811
    client, made, _ = two_users
    as_user(client, "sita")
    alone = {"mode": "selfie", "callback_url": "https://example.com/hook"}
    assert client.post("/v1/selfie/sessions", json=alone).status_code == 403
    sid, token = link(client)  # inside ID check: no module needed, and no liveness result without a match
    assert send(client, eyes, token).status_code == 202
    worker.wait_idle()
    taken = result(client, sid)
    assert "liveness" not in taken and client.get(f"/v1/checks/{taken['selfie_check_id']}").status_code == 403
    assert taken["selfie_check_id"] not in [c["id"] for c in client.get("/v1/checks").json()["items"]]
    assert client.get("/v1/checks?kind=selfie").status_code == 403
    assert client.get("/v1/checks?kind=document").status_code == 200

    as_admin(client)
    sita = next(u for u in client.get("/v1/users").json()["items"] if u["username"] == "sita")
    assert client.put(f"/v1/users/{sita['id']}/selfie", json={"enabled": True}).json()["selfie_access"] is True

    as_user(client, "sita")
    key = client.post("/v1/profiles/kyc/keys", json={}).json()["key"]
    _, token = link(client)
    assert client.get("/v1/checks?kind=selfie").status_code == 200

    as_admin(client)  # taken away: her links and keys stop making selfie checks
    client.put(f"/v1/users/{sita['id']}/selfie", json={"enabled": False})
    client.cookies.clear()
    assert client.get(f"/v1/checks?kind=selfie", headers={"X-API-Key": key}).status_code == 403
    assert client.post("/v1/selfie/sessions", json={"mode": "selfie", "callback_url": "https://example.com/hook"}, headers={"X-API-Key": key}).status_code == 403
