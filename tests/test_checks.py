from app.services.checks import combine
from tests.conftest import ADMIN, CLIENT, upload_check


def test_keys_are_required(client):
    assert client.post("/v1/checks").status_code in (401, 422)
    assert client.get("/v1/checks", headers=CLIENT).status_code == 401  # list is admin only
    assert client.get("/v1/checks", headers=ADMIN).status_code == 200
    assert client.get("/v1/checks", headers={"X-API-Key": "nope"}).status_code == 401


def test_both_real_is_likely_real(client, engines):
    res = upload_check(client, doc_type="Passport", external_ref="kyc-1")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["verdict"] == "likely_real"
    assert body["flagged"] is False
    assert body["doc_type_hint"] == "passport"
    assert body["external_ref"] == "kyc-1"
    assert body["review"]["status"] == "pending"
    assert client.get(f"/v1/checks/{body['id']}", headers=CLIENT).json()["id"] == body["id"]
    img = client.get(body["image"]["url"], headers=CLIENT)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


def test_docshield_fake_flags_for_review(client, engines):
    engines.docshield.result["verdict"] = "fake"
    body = upload_check(client, doc_type="citizenship").json()
    assert body["verdict"] == "suspected_fake"
    assert body["flagged"] is True
    assert body["flag_reasons"] == ["docshield_fake"]
    assert "docuguard_not_trained_for:citizenship" in body["notes"]


def test_engine_failure_is_inconclusive_and_other_engine_still_runs(client, engines):
    engines.docshield.error = "server down"
    body = upload_check(client).json()
    assert body["verdict"] == "inconclusive"
    assert body["flagged"] is True
    assert body["docshield_error"] == "server down"
    assert body["docuguard"]["verdict"] == "real"


def test_fake_wins_over_failure(client, engines):
    engines.docshield.error = "server down"
    engines.docuguard.verdict = "fake"
    body = upload_check(client).json()
    assert body["verdict"] == "suspected_fake"
    assert body["flag_reasons"] == ["docuguard_fake", "docshield_unavailable"]


def test_rejects_non_images(client):
    res = client.post("/v1/checks", headers=CLIENT, files={"image": ("x.png", b"not an image", "image/png")})
    assert res.status_code == 422


def test_review_creates_one_training_sample_and_updates_it(client):
    check = upload_check(client, doc_type="citizenship").json()
    res = client.post(f"/v1/checks/{check['id']}/review", headers=ADMIN,
                      json={"label": "fake", "doc_type": "citizenship", "fraud_type": "Photo Replacement", "reviewer": "Sita"})
    assert res.status_code == 200, res.text
    review = res.json()["review"]
    assert review["status"] == "reviewed" and review["label"] == "fake" and review["by"] == "Sita"
    assert review["fraud_type"] == "photo_replacement"
    sample_id = review["training_sample_id"]
    assert sample_id

    # change of mind: same sample, new label, fraud type cleared
    res = client.post(f"/v1/checks/{check['id']}/review", headers=ADMIN, json={"label": "real", "doc_type": "citizenship"})
    assert res.json()["review"]["training_sample_id"] == sample_id

    samples = client.get("/v1/training/samples", headers=ADMIN).json()
    assert len(samples["items"]) == 1
    s = samples["items"][0]
    assert (s["label"], s["fraud_type"], s["source"], s["check_id"]) == ("real", None, "review", check["id"])
    assert client.get(s["image_url"], headers=ADMIN).status_code == 200


def test_review_needs_admin(client):
    check = upload_check(client).json()
    res = client.post(f"/v1/checks/{check['id']}/review", headers=CLIENT, json={"label": "real", "doc_type": "passport"})
    assert res.status_code == 401


def test_queue_lists_pending_flagged_first(client, engines):
    upload_check(client, color=(1, 1, 1))
    engines.docshield.result["verdict"] = "fake"
    flagged = upload_check(client, color=(2, 2, 2)).json()
    items = client.get("/v1/checks?review_status=pending", headers=ADMIN).json()["items"]
    assert items[0]["id"] == flagged["id"]
    assert client.get("/v1/checks?flagged=true", headers=ADMIN).json()["total"] == 1


def test_combine_rules():
    real = {"verdict": "real"}
    fake = {"verdict": "fake"}
    assert combine(real, None, real, None)[:2] == ("likely_real", False)
    assert combine(fake, None, real, None)[:3] == ("suspected_fake", True, ["docshield_fake"])
    assert combine(None, "x", None, "y")[0] == "inconclusive"
    assert combine(None, None, None, None)[0] == "inconclusive"
