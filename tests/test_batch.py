"""Several images of one person sent together: a document and a selfie / passport-size photo."""

from types import SimpleNamespace

from app.rules.identity import match_percent
from app.services import worker
from tests.conftest import CLIENT, fake_face, png


def send(client, items, ref="p1"):
    files = [("images", (f"{i}.png", png((20 * i + 5, 40, 90)), "image/png")) for i, _ in enumerate(items)]
    res = client.post("/v1/checks/batch", headers=CLIENT, files=files, data={"doc_types": [t for t in items], "external_ref": ref})
    worker.wait_idle(60)
    return res


def customer(client, ref="p1"):
    return client.get(f"/v1/customers/{ref}", headers=CLIENT).json()


def test_percent_follows_the_bands():
    s = SimpleNamespace(face_different_threshold=0.12, face_match_threshold=0.35)
    assert match_percent(-0.2, s) == 0 and match_percent(0.0, s) == 0
    assert match_percent(0.12, s) == 35 and match_percent(0.35, s) == 80 and match_percent(0.9, s) == 100
    assert match_percent(0.1, s) < match_percent(0.2, s) < match_percent(0.5, s)


def test_same_person_on_document_and_selfie_matches_and_passes(client, engines):
    engines.face.faces = [fake_face(seed=5)]          # every image shows the same person
    res = send(client, ["selfie", "citizenship_front"])  # the selfie is listed first
    assert res.status_code == 202 and res.json()["external_ref"] == "p1"
    body = customer(client)
    assert [d["doc_type"] for d in body["documents"]] == ["citizenship_front", "selfie"]  # photos are checked last
    pair = body["face_pairs"][0]
    assert pair["status"] == "match" and pair["percent"] >= 80 and pair["similarity"] > 0.99
    selfie = body["documents"][1]
    assert selfie["verdict"] == "likely_real"


def test_a_selfie_of_someone_else_is_not_passed(client, engines):
    res = send(client, ["citizenship_front", "selfie"])  # each image shows a different person
    body = customer(client)
    pair = body["face_pairs"][0]
    assert pair["status"] != "match" and pair["percent"] < 80
    assert body["documents"][1]["verdict"] in ("inconclusive", "suspected_fake")


def test_a_selfie_alone_is_only_checked_for_a_face(client, engines):
    send(client, ["selfie"], ref="solo")
    doc = customer(client, "solo")["documents"][0]
    assert doc["verdict"] == "inconclusive"            # nothing to compare it with yet
    engines.face.faces = []
    send(client, ["selfie"], ref="noface")
    doc = customer(client, "noface")["documents"][0]
    assert doc["verdict"] == "inconclusive" and "face_not_found" in doc["flag_reasons"]


def test_a_selfie_skips_the_document_engines(client, engines):
    send(client, ["selfie"], ref="skip")
    check = client.get("/v1/checks", headers=CLIENT, params={"external_ref": "skip"}).json()["items"][0]
    assert check["docshield"] is None and check["docuguard"] is None
    assert "photo_only" in check["notes"]


def test_the_ref_is_made_up_when_left_empty_and_the_count_is_limited(client, engines):
    res = client.post("/v1/checks/batch", headers=CLIENT, files=[("images", ("a.png", png(), "image/png"))])
    worker.wait_idle(60)
    assert res.json()["external_ref"].startswith("person-")
    many = [("images", (f"{i}.png", png((i, 1, 1)), "image/png")) for i in range(11)]
    assert client.post("/v1/checks/batch", headers=CLIENT, files=many).status_code == 422


def test_a_tight_portrait_the_detector_is_unsure_of_still_passes_when_it_matches(client, engines):
    engines.face.faces = [fake_face(seed=5, score=0.7)]   # below the 80% photo bar
    send(client, ["citizenship_front", "passport_photo"])
    doc = customer(client)["documents"][1]
    assert doc["verdict"] == "likely_real" and "low_confidence_face" not in doc["flag_reasons"]
