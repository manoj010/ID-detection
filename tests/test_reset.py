"""Delete all data, the swapped-reasons fix and the photo box."""

from pathlib import Path

from app.config import get_settings
from app.engines.docshield import normalize
from app.services.checks import fix_regions
from tests.conftest import CLIENT, upload_check

CONFIRM = {"confirm": "DELETE ALL DATA"}


def seed(client):
    body = upload_check(client, external_ref="cust-1", doc_type="passport").json()
    client.post(f"/v1/checks/{body['id']}/review", headers=CLIENT,
                json={"label": "fake", "doc_type": "passport", "fraud_type": "x", "by": "t"})
    return body


def files_in(name):
    return [p for p in (get_settings().storage_dir / name).rglob("*") if p.is_file()]


def test_summary_counts(client):
    seed(client)
    s = client.get("/v1/data/summary", headers=CLIENT).json()
    assert s["checks"] == 1 and s["customers"] == 1 and s["training_samples"] == 1 and s["files"] >= 2


def test_needs_the_exact_phrase(client):
    seed(client)
    for bad in ({"confirm": ""}, {"confirm": "delete all data"}, {"confirm": "yes"}):
        assert client.post("/v1/data/reset", headers=CLIENT, json=bad).status_code == 422
    assert client.get("/v1/data/summary", headers=CLIENT).json()["checks"] == 1


def test_reset_deletes_data_and_files_but_keeps_config(client):
    seed(client)
    client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_model": "my-model"}})
    mine = client.post("/v1/rules", headers=CLIENT, json={"name": "Mine", "kind": "prompt", "text": "x"}).json()
    assert files_in("uploads") and files_in("samples")

    res = client.post("/v1/data/reset", headers=CLIENT, json=CONFIRM).json()
    assert res["deleted"]["checks"] == 1 and res["files_removed"] >= 2 and res["config_reset"] is False
    s = client.get("/v1/data/summary", headers=CLIENT).json()
    assert (s["checks"], s["customers"], s["training_samples"], s["files"]) == (0, 0, 0, 0)
    assert not files_in("uploads") and not files_in("samples") and not files_in("faces")
    assert (get_settings().storage_dir / "uploads").is_dir()          # folders stay, ready for new uploads
    assert get_settings().docshield_model == "my-model"                # settings kept
    assert any(r["id"] == mine["id"] for r in client.get("/v1/rules", headers=CLIENT).json()["items"])
    assert upload_check(client).status_code == 201                      # still works afterwards


def test_reset_with_config_restores_defaults(client):
    mine = client.post("/v1/rules", headers=CLIENT, json={"name": "Mine", "kind": "prompt", "text": "x"}).json()
    client.put("/v1/settings", headers=CLIENT, json={"values": {"docshield_model": "my-model"}})
    client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 55})
    assert client.post("/v1/data/reset", headers=CLIENT, json={**CONFIRM, "include_config": True}).json()["config_reset"] is True
    items = client.get("/v1/rules", headers=CLIENT).json()["items"]
    assert not any(r["id"] == mine["id"] for r in items) and any(r["key"] == "names_are_names" for r in items)
    assert get_settings().docshield_model != "my-model"
    assert client.get("/v1/rules/confidence", headers=CLIENT).json()["items"][0]["min_confidence"] == 80


def test_blocked_while_a_check_is_processing(client):
    from app import db as db_module
    from app.models import Check
    body = upload_check(client).json()
    with db_module.session_factory()() as db:
        db.get(Check, body["id"]).status = "processing"
        db.commit()
    res = client.post("/v1/data/reset", headers=CLIENT, json=CONFIRM)
    assert res.status_code == 409 and "still being processed" in res.json()["detail"]
    assert client.get("/v1/data/summary", headers=CLIENT).json()["checks"] == 1


# ── reasons under the wrong heading ──────────────────────────────────────────

def test_reasons_that_contradict_the_verdict_are_moved():
    got = normalize({"verdict": "fake", "confidence": 95, "fake_indicators": [], "real_indicators": ["Incorrect date pairing"]})
    assert got["fake_indicators"] == ["Incorrect date pairing"] and got["real_indicators"] == [] and got["reasons_swapped"] is True
    got = normalize({"verdict": "real", "fake_indicators": ["clean print"], "real_indicators": []})
    assert got["real_indicators"] == ["clean print"] and got["reasons_swapped"] is True
    ok = normalize({"verdict": "fake", "fake_indicators": ["a"], "real_indicators": ["b"]})
    assert ok["fake_indicators"] == ["a"] and ok["reasons_swapped"] is False


# ── photo box ────────────────────────────────────────────────────────────────

def test_photo_box_comes_from_the_face_detector_and_thin_boxes_go():
    ds = {"regions": [
        {"label": "Photo", "reason": "r", "left": 20, "top": 40, "width": 30, "height": 0.2},      # wrong and flat
        {"label": "Seal", "reason": "r", "left": 70, "top": 10, "width": 20, "height": 20},
        {"label": "Line", "reason": "r", "left": 10, "top": 10, "width": 40, "height": 0.4},       # too thin
    ]}
    face = {"photo": {"bbox": [50, 100, 150, 250]}}
    fix_regions(ds, face, 500, 500)
    labels = [r["label"] for r in ds["regions"]]
    assert labels == ["Photo", "Seal"]
    photo = ds["regions"][0]
    assert (photo["left"], photo["top"], photo["width"], photo["height"]) == (10.0, 20.0, 20.0, 30.0)
    assert photo["box_from"] == "face_detector"
    assert ds["regions"][1]["left"] == 70                                                           # others untouched
