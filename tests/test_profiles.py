"""Profiles: use cases (kyc, insurance...) with their own keys and settings, over one set of defaults."""

from app.db import session_factory
from app.models import Check, Profile
from app.services import profiles, worker
from tests.conftest import CLIENT, fake_face, png

DOB_17 = {"full_name_en": "Ram Sharma", "date_of_birth_ad": "2005-06-01", "issue_date_ad": "2022-11-01"}


KYC = {"confidence": {"docshield": 90, "docuguard": 90, "face": 80}, "rules": {"min_age_at_issue": {"pattern": "16"}}}
INSURANCE = {"confidence": {"docshield": 85, "docuguard": 80, "face": 75}, "rules": {"min_age_at_issue": {"pattern": "18"}}}


def make(client, slug="kyc", **body):
    res = client.post("/v1/profiles", headers=CLIENT, json={"name": slug.upper(), "slug": slug, **body})
    assert res.status_code == 201, res.text
    return res.json()


def key_for(client, slug):
    res = client.post(f"/v1/profiles/{slug}/keys", headers=CLIENT, json={"label": "test"})
    assert res.status_code == 201
    return {"X-API-Key": res.json()["key"]}


def send(client, headers=CLIENT, color=(200, 30, 30), **form):
    return client.post("/v1/checks", headers=headers, files={"image": ("id.png", png(color), "image/png")}, data=form)


def test_default_profile_exists_and_owns_every_check(client, engines):
    items = client.get("/v1/profiles", headers=CLIENT).json()["items"]
    assert [p["slug"] for p in items] == ["default"] and items[0]["is_default"]
    body = send(client).json()
    assert body["profile"] == "default"


def test_create_with_settings_and_see_what_differs(client, engines):
    made = make(client, "kyc", overrides=KYC)
    assert made["confidence"]["docuguard"]["value"] == 90 and made["confidence"]["docuguard"]["overridden"]
    assert made["confidence"]["docuguard"]["default"] == 80
    age = next(r for r in made["rules"] if r["key"] == "min_age_at_issue")
    assert age["pattern"] == "16" and age["default_pattern"] == "16"


def test_bad_settings_are_refused_with_a_reason(client, engines):
    for bad, word in [({"confidence": {"docshield": 150}}, "between"),
                      ({"confidence": {"nothing": 90}}, "Unknown module"),
                      ({"rules": {"no_such_rule": {"enabled": False}}}, "No rule"),
                      ({"rules": {"min_age_at_issue": {"pattern": "old"}}}, "minimum age"),
                      ({"doc_types": ["passport", "visa"]}, "Unknown document type"),
                      ({"face": {"match_threshold": 5}}, "between"),
                      ({"wat": 1}, "Unknown setting")]:
        res = client.post("/v1/profiles", headers=CLIENT, json={"name": "x", "slug": "x", "overrides": bad})
        assert res.status_code == 422 and word in res.json()["detail"], (bad, res.text)
    make(client, "dup")
    assert client.post("/v1/profiles", headers=CLIENT, json={"name": "Dup", "slug": "dup"}).status_code == 422


def test_a_confidence_bar_applies_only_to_its_profile(client, engines):
    make(client, "strict", overrides={"confidence": {"docshield": 95}})   # DocShield says real at 90
    assert send(client).json()["verdict"] == "likely_real"                 # default bar is 80
    strict = send(client, color=(4, 4, 4), profile="strict").json()
    assert strict["profile"] == "strict"
    assert strict["verdict"] == "inconclusive" and "low_confidence_docshield" in strict["flag_reasons"]
    assert send(client, color=(9, 9, 9), profile="strict").json()["rules"]["confidence"]["bars"]["docshield"] == 95
    assert client.get("/v1/rules/confidence", headers=CLIENT).json()  # the global bars are untouched
    assert send(client, color=(7, 7, 7)).json()["rules"]["confidence"]["bars"]["docshield"] == 80


def test_a_bar_can_be_switched_off_for_a_profile(client, engines):
    make(client, "loose", overrides={"confidence": {"docshield": False}})
    body = send(client, profile="loose").json()
    assert "docshield" not in body["rules"]["confidence"]["bars"]


def test_minimum_age_differs_per_profile(client, engines):
    engines.docshield.result["fields"] = DOB_17                      # 17 when the card was issued
    make(client, "insurance", overrides=INSURANCE)                    # minimum age 18
    default = send(client, doc_type="national_id_front").json()
    assert "min_age_at_issue" not in default["flag_reasons"]
    ins = send(client, color=(3, 3, 3), doc_type="national_id_front", profile="insurance").json()
    assert ins["verdict"] == "suspected_fake" and "min_age_at_issue" in ins["flag_reasons"]


def test_a_rule_can_be_switched_off_or_softened_for_a_profile(client, engines):
    engines.docshield.result["fields"] = DOB_17
    make(client, "kids", overrides={"rules": {"min_age_at_issue": {"enabled": False}}})
    assert "min_age_at_issue" not in send(client, doc_type="national_id_front", profile="kids").json()["flag_reasons"]
    make(client, "soft", overrides={"rules": {"min_age_at_issue": {"pattern": "18", "severity": "warn"}}})
    body = send(client, color=(5, 5, 5), doc_type="national_id_front", profile="soft").json()
    assert body["verdict"] == "inconclusive" and "min_age_at_issue" in body["flag_reasons"]
    # the stored rule did not change
    rule = next(r for r in client.get("/v1/rules", headers=CLIENT).json()["items"] if r["key"] == "min_age_at_issue")
    assert rule["pattern"] == "16" and rule["severity"] == "fail"


def test_a_profile_can_limit_the_document_types(client, engines):
    make(client, "citizen", overrides={"doc_types": ["citizenship_front", "selfie"]})
    assert send(client, profile="citizen", doc_type="passport").status_code == 422
    assert send(client, profile="citizen").status_code == 422                      # type needed
    assert send(client, profile="citizen", doc_type="citizenship_front").status_code == 201
    assert send(client, doc_type="passport").status_code == 201                    # the default is not limited


def test_a_key_means_its_profile_and_sees_only_its_own(client, engines):
    make(client, "kyc")
    make(client, "insurance")
    kyc, ins = key_for(client, "kyc"), key_for(client, "insurance")
    mine = send(client, kyc).json()
    assert mine["profile"] == "kyc"
    assert send(client, kyc, profile="insurance", color=(8, 8, 8)).json()["profile"] == "kyc"   # cannot pick another
    theirs = send(client, ins, color=(9, 9, 9)).json()
    assert [c["id"] for c in client.get("/v1/checks", headers=kyc).json()["items"]] != []
    assert all(c["profile"] == "kyc" for c in client.get("/v1/checks", headers=kyc).json()["items"])
    assert client.get(f"/v1/checks/{theirs['id']}", headers=kyc).status_code == 404
    assert client.get(f"/v1/checks/{theirs['id']}/image", headers=kyc).status_code == 404
    assert client.get(f"/v1/checks/{theirs['id']}", headers=CLIENT).status_code == 200   # admin sees all
    assert client.delete(f"/v1/checks/{theirs['id']}", headers=kyc).status_code == 404


def test_a_profile_key_cannot_change_settings_or_review(client, engines):
    make(client, "kyc")
    kyc = key_for(client, "kyc")
    check = send(client, kyc).json()
    for method, url in [("get", "/v1/profiles"), ("get", "/v1/rules"), ("get", "/v1/settings"),
                        ("get", "/v1/training/samples"), ("post", "/v1/data/reset")]:
        assert getattr(client, method)(url, headers=kyc).status_code == 403, url
    res = client.post(f"/v1/checks/{check['id']}/review", headers=kyc, json={"label": "real", "doc_type": "passport"})
    assert res.status_code == 403


def test_a_wrong_or_revoked_key_is_refused_when_the_server_has_a_main_key(client, engines, monkeypatch):
    make(client, "kyc")
    created = client.post("/v1/profiles/kyc/keys", headers=CLIENT, json={}).json()
    monkeypatch.setattr(get_settings_obj(), "api_key", "main-key")
    assert client.get("/v1/checks", headers={"X-API-Key": "idv_nope"}).status_code == 401
    assert client.get("/v1/checks", headers={"X-API-Key": created["key"]}).status_code == 200
    assert client.get("/v1/profiles", headers={"X-API-Key": "main-key"}).status_code == 200
    assert client.delete(f"/v1/profiles/kyc/keys/{created['id']}", headers={"X-API-Key": "main-key"}).status_code == 200
    assert client.get("/v1/checks", headers={"X-API-Key": created["key"]}).status_code == 401


def get_settings_obj():
    from app.config import get_settings
    return get_settings()


def test_only_the_hash_of_a_key_is_kept(client, engines):
    make(client, "kyc")
    created = client.post("/v1/profiles/kyc/keys", headers=CLIENT, json={}).json()
    listed = client.get("/v1/profiles/kyc/keys", headers=CLIENT).json()["items"][0]
    assert "key" not in listed and listed["prefix"] == created["key"][:8]
    renamed = client.patch(f"/v1/profiles/kyc/keys/{created['id']}", headers=CLIENT, json={"label": "production"})
    assert renamed.status_code == 200 and renamed.json()["label"] == "production"
    cleared = client.patch(f"/v1/profiles/kyc/keys/{created['id']}", headers=CLIENT, json={"label": ""})
    assert cleared.status_code == 200 and cleared.json()["label"] is None
    with session_factory()() as db:
        from app.models import ProfileKey
        row = db.get(ProfileKey, created["id"])
        assert created["key"] not in (row.key_hash, row.prefix) and len(row.key_hash) == 64


def test_customers_are_kept_apart_per_profile(client, engines):
    engines.face.faces = [fake_face(seed=5)]                           # the same person everywhere
    make(client, "kyc")
    make(client, "insurance")
    send(client, color=(1, 1, 1), external_ref="p1", doc_type="citizenship_front", profile="kyc")
    sent = send(client, color=(2, 2, 2), external_ref="p1", doc_type="selfie", profile="insurance").json()
    assert sent["rules"]["identity"]["documents"] == []                 # nothing of kyc is visible here
    assert sent["rules"]["identity"]["other_customers"] == {}
    kyc = client.get("/v1/customers/p1", headers=CLIENT, params={"profile": "kyc"}).json()
    ins = client.get("/v1/customers/p1", headers=CLIENT, params={"profile": "insurance"}).json()
    assert len(kyc["documents"]) == 1 and len(ins["documents"]) == 1 and kyc["face_pairs"] == []
    listed = client.get("/v1/customers", headers=CLIENT).json()["items"]
    assert sorted(c["profile"] for c in listed if c["external_ref"] == "p1") == ["insurance", "kyc"]
    only = client.get("/v1/customers", headers=CLIENT, params={"profile": "kyc"}).json()["items"]
    assert [c["profile"] for c in only] == ["kyc"]


def test_face_thresholds_and_ocr_are_per_profile(client, engines):
    make(client, "tight", overrides={"face": {"match_threshold": 0.6}, "ocr_enabled": True})
    with session_factory()() as db:
        eff = profiles.effective(db, profiles.by_slug(db, "tight"))
        assert eff.settings.face_match_threshold == 0.6 and eff.settings.ocr_enabled is True
        base = profiles.effective(db, profiles.default_profile(db))
        assert base.settings.face_match_threshold == 0.35 and base.settings.ocr_enabled is False
    desc = client.get("/v1/profiles/tight", headers=CLIENT).json()
    assert desc["face"]["match_threshold"] == {"default": 0.35, "value": 0.6, "overridden": True, "min": 0.0, "max": 1.0}
    assert desc["ocr_enabled"]["overridden"] is True


def test_a_callback_secret_signs_for_that_profile_and_is_never_shown(client, engines):
    made = make(client, "hook", overrides={"callback_secret": "s3cret"})
    assert "s3cret" not in str(made) and made["callback_secret_set"] is True
    assert worker.signature(b"{}", "s3cret") != worker.signature(b"{}")
    assert worker.signature(b"{}", "s3cret") == worker.signature(b"{}", "s3cret")


def test_update_replace_and_delete(client, engines):
    make(client, "kyc", overrides=KYC)
    res = client.put("/v1/profiles/kyc", headers=CLIENT, json={"name": "KYC strict", "overrides": {}})
    assert res.json()["name"] == "KYC strict" and res.json()["confidence"]["docuguard"]["overridden"] is False
    assert client.put("/v1/profiles/default", headers=CLIENT, json={"overrides": {}}).status_code == 422
    assert client.delete("/v1/profiles/default", headers=CLIENT).status_code == 409
    send(client, profile="kyc")
    assert client.delete("/v1/profiles/kyc", headers=CLIENT).status_code == 409    # it has checks
    make(client, "empty")
    key_for(client, "empty")
    with session_factory()() as db:
        from sqlalchemy import text
        db.execute(text("PRAGMA foreign_keys=ON"))
    assert client.delete("/v1/profiles/empty", headers=CLIENT).status_code == 200
    assert client.get("/v1/profiles/empty", headers=CLIENT).status_code == 404


def test_older_checks_move_to_the_default_profile(client, engines):
    body = send(client).json()
    with session_factory()() as db:
        check = db.get(Check, body["id"])
        check.profile_id = check.profile_slug = None
        db.commit()
        profiles.seed_defaults(db)
        db.refresh(check)
        default = db.query(Profile).filter_by(is_default=True).one()
        assert check.profile_id == default.id and check.profile_slug == "default"


def test_saving_without_the_secret_keeps_it_and_empty_removes_it(client, engines):
    make(client, "hook", overrides={"callback_secret": "s3cret"})
    saved = client.put("/v1/profiles/hook", headers=CLIENT, json={"overrides": {"confidence": {"docshield": 90}}}).json()
    assert saved["callback_secret_set"] is True
    cleared = client.put("/v1/profiles/hook", headers=CLIENT, json={"overrides": {"callback_secret": ""}}).json()
    assert cleared["callback_secret_set"] is False
