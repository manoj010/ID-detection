"""Guards against slow patterns, held-up workers, guessed passwords and leaking details."""

import threading
import time

from app.config import get_settings
from app.services import users, worker
from app.services.profiles import MAX_OWN_RULES
from tests.conftest import upload_check
from tests.test_users import signed_out  # noqa: F401  (fixture)

SLOW = r"(a|a)*$"  # takes for ever on a long run of "a" followed by something else


def rule(**more):
    return {"name": "Slow", "kind": "field", "field": "full_name_en", "op": "not_matches", "pattern": SLOW, **more}


def test_a_slow_pattern_is_stopped_and_a_person_looks(client, engines):
    client.post("/v1/profiles", json={"name": "KYC", "slug": "kyc"})
    assert client.post("/v1/profiles/kyc/rules", json=rule(severity="note")).status_code == 201
    engines.docshield.result["fields"] = {"full_name_en": "a" * 60 + "!"}
    started = time.monotonic()
    result = upload_check(client, profile="kyc").json()
    assert time.monotonic() - started < 5
    [issue] = [i for i in result["rules"]["fields"]["issues"] if i.get("rule") == "Slow"]
    assert issue["severity"] == "warn" and "too long" in issue["detail"]
    assert result["verdict"] == "inconclusive"


def test_patterns_are_checked_when_saved(client):
    client.post("/v1/profiles", json={"name": "KYC", "slug": "kyc"})
    for bad in ("(", "x" * 256):
        assert client.post("/v1/profiles/kyc/rules", json=rule(pattern=bad)).status_code == 422
    made = client.post("/v1/profiles/kyc/rules", json=rule(pattern="x")).json()["rule"]
    long = {"rules": {made["id"]: {"pattern": "x" * 256}}}
    assert client.put("/v1/profiles/kyc", json={"overrides": long}).status_code == 422


def test_a_project_has_a_limit_of_own_rules(client):
    client.post("/v1/profiles", json={"name": "KYC", "slug": "kyc"})
    for i in range(MAX_OWN_RULES):
        assert client.post("/v1/profiles/kyc/rules", json=rule(name=f"r{i}")).status_code == 201
    assert client.post("/v1/profiles/kyc/rules", json=rule()).status_code == 422


def test_a_dead_callback_receiver_does_not_hold_up_checks(client, engines, monkeypatch):
    release = threading.Event()

    monkeypatch.setattr(worker, "_callback_only", lambda check_id: release.wait(10))
    try:
        for i in range(get_settings().check_workers + 1):
            last = upload_check(client, color=(i * 40, 9, 9), mode="async", callback_url="https://example.test/x").json()
        end = time.monotonic() + 5
        while client.get(f"/v1/checks/{last['id']}").json()["status"] != "done":
            assert time.monotonic() < end, "the check waited behind callbacks"
            time.sleep(0.05)
    finally:
        release.set()
        worker.wait_idle()


def test_the_default_password_must_be_changed_on_a_network_server(signed_out, monkeypatch):
    monkeypatch.setattr(get_settings(), "host", "0.0.0.0")
    res = signed_out.post("/v1/auth/login", json={"username": users.DEFAULT_USERNAME, "password": users.DEFAULT_PASSWORD})
    assert res.json()["user"]["must_change_password"] is True
    assert signed_out.get("/v1/profiles").status_code == 403


def test_guessing_many_names_from_one_address_is_stopped(signed_out, monkeypatch):
    monkeypatch.setattr(users, "_failures", {})
    monkeypatch.setattr(users, "MAX_ADDRESS_FAILURES", 3)
    codes = [signed_out.post("/v1/auth/login", json={"username": f"u{i}@x.com", "password": "nope"}).status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]


def test_failure_details_are_not_public(signed_out, engines, monkeypatch):
    broken = {"configured": True, "working": False, "probe": {"error": "no route to 10.0.0.5"},
              "last_ok_at": None, "last_error": "10.0.0.5 refused", "last_error_at": None}
    monkeypatch.setattr(engines.docshield, "health", lambda: broken)
    assert "10.0.0.5" not in signed_out.get("/health").text
    signed_out.post("/v1/auth/login", json={"username": users.DEFAULT_USERNAME, "password": users.DEFAULT_PASSWORD})
    assert "10.0.0.5" in signed_out.get("/health").text


def test_documents_are_not_cached_and_pages_cannot_be_framed(client):
    api = client.get("/v1/checks")
    assert api.headers["cache-control"] == "no-store"
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache"
    assert page.headers["x-frame-options"] == "SAMEORIGIN" and page.headers["x-content-type-options"] == "nosniff"


def test_model_names_are_for_the_superadmin(signed_out):
    signed_out.post("/v1/auth/login", json={"username": users.DEFAULT_USERNAME, "password": users.DEFAULT_PASSWORD})
    assert signed_out.get("/health").json()["docshield"]["model"]
    signed_out.post("/v1/users", json={"username": "sita", "password": "Test-pass-12345"})
    signed_out.post("/v1/auth/login", json={"username": "sita", "password": "Test-pass-12345"})
    health = signed_out.get("/health").json()
    assert health["admin"] is False and health["docshield"]["model"] == "" and "models_dir" not in health["face"]
