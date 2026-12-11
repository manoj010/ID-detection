"""Rate limit, deleting data for good, the activity log, and email links."""

import re
from datetime import timedelta

import pytest

from app import storage
from app.config import get_settings
from app.db import session_factory
from app.models import Check, TrainingSample, utcnow
from app.services import mail, purge, usage, users
from tests.conftest import png, upload_check
from tests.test_users import signed_out  # noqa: F401  (fixture)

SIGNUP = {"username": "new@example.com", "password": "Str0ng-pass-1", "password_confirmation": "Str0ng-pass-1",
          "full_name": "New Person", "company": "Acme", "phone": "+977 9800000000", "industry": "Other"}


def as_superadmin(client):
    client.cookies.clear()
    assert client.post("/v1/auth/login", json={"username": users.DEFAULT_USERNAME, "password": users.DEFAULT_PASSWORD}).status_code == 200


def sign_up(client, **more):
    client.cookies.clear()
    res = client.post("/v1/auth/signup", json={**SIGNUP, **more})
    assert res.status_code == 201, res.text
    return res.json()


def stored_files():
    root = get_settings().storage_dir
    return {p.name for folder in ("uploads", "faces", "samples") for p in (root / folder).rglob("*") if p.is_file()}


def test_one_account_cannot_fill_the_queue(signed_out, monkeypatch):
    monkeypatch.setattr(get_settings(), "checks_per_minute", 2)
    monkeypatch.setattr(usage, "_recent", {})
    sign_up(signed_out)
    codes = [upload_check(signed_out, color=(i * 50, 1, 1)).status_code for i in range(3)]
    assert codes == [201, 201, 429]
    as_superadmin(signed_out)  # not limited, even on that project
    assert upload_check(signed_out, color=(7, 7, 7), profile="acme").status_code == 201


def test_deleting_a_project_removes_its_documents(client):
    client.post("/v1/profiles", json={"name": "KYC", "slug": "kyc"})
    check = upload_check(client, color=(11, 22, 33), profile="kyc").json()
    client.post(f"/v1/checks/{check['id']}/review", json={"label": "real", "doc_type": "passport"})
    kept = upload_check(client, color=(44, 55, 66)).json()
    before = stored_files()

    assert client.delete("/v1/profiles/kyc").status_code == 409  # not without saying so
    assert client.delete("/v1/profiles/kyc?with_checks=true").json()["checks"] == 1

    assert client.get(f"/v1/checks/{check['id']}").status_code == 404
    assert client.get(f"/v1/checks/{kept['id']}").status_code == 200
    with session_factory()() as db:
        assert db.query(TrainingSample).count() == 0
    sha = check["image"]["sha256"][:32]
    assert any(n.startswith(sha) for n in before) and not any(n.startswith(sha) for n in stored_files())


def test_deleting_a_user_with_their_data(signed_out):
    sign_up(signed_out)
    check = upload_check(signed_out, color=(9, 99, 9)).json()
    as_superadmin(signed_out)
    uid = next(u["id"] for u in signed_out.get("/v1/users").json()["items"] if u["username"] == "new@example.com")
    assert signed_out.delete(f"/v1/users/{uid}").status_code == 409
    res = signed_out.delete(f"/v1/users/{uid}?with_data=true").json()
    assert res["projects"] == ["acme"] and res["checks"] == 1
    assert signed_out.get(f"/v1/checks/{check['id']}").status_code == 404
    assert "acme" not in [p["slug"] for p in signed_out.get("/v1/profiles").json()["items"]]


def test_deleting_a_user_keeps_projects_others_share(client):
    for name in ("one", "two"):
        client.post("/v1/users", json={"username": name, "password": "Test-pass-12345"})
    client.post("/v1/profiles", json={"name": "Shared", "slug": "shared", "access_users": ["one", "two"],
                                      "access_roles": {"two": "viewer"}})
    uid = next(u["id"] for u in client.get("/v1/users").json()["items"] if u["username"] == "one")
    assert client.delete(f"/v1/users/{uid}?with_data=true").json()["projects"] == []
    assert client.get("/v1/profiles/shared").json()["access_roles"] == {"two": "owner"}


def test_old_checks_are_deleted_when_asked(client, monkeypatch):
    old, new = upload_check(client, color=(1, 2, 3)).json(), upload_check(client, color=(3, 2, 1)).json()
    with session_factory()() as db:
        row = db.get(Check, old["id"])
        row.created_at = utcnow() - timedelta(days=40)
        path = storage.absolute(row.image_path)
        db.commit()
        assert purge.purge_old(db) == 0  # kept for ever unless a number of days is set
        monkeypatch.setattr(get_settings(), "retention_days", 30)
        assert purge.purge_old(db) == 1
    assert not path.exists()
    assert client.get(f"/v1/checks/{old['id']}").status_code == 404
    assert client.get(f"/v1/checks/{new['id']}").status_code == 200


def test_changes_are_logged_without_secrets(client):
    client.post("/v1/profiles", json={"name": "KYC", "slug": "kyc"})
    client.put("/v1/profiles/kyc", json={"overrides": {"confidence": {"docshield": False}, "callback_secret": "s3cret"}})
    client.put("/v1/settings", json={"values": {"smtp_password": "hunter22"}})
    log = client.get("/v1/audit").json()
    assert [e["action"] for e in log["items"]][:3] == ["settings changed", "project changed", "project created"]
    assert log["items"][1]["detail"]["after"]["settings"] == {"confidence": {"docshield": False}}
    assert "s3cret" not in str(log) and "hunter22" not in str(log)
    assert client.get("/v1/audit?q=project").json()["total"] == 2


def test_only_a_superadmin_reads_the_log(signed_out):
    sign_up(signed_out)
    assert signed_out.get("/v1/audit").status_code == 403


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "mail.test")
    monkeypatch.setattr(get_settings(), "public_url", "https://id.example.test/")
    monkeypatch.setattr(mail, "_send_later", lambda to, subject, body: sent.append((to, body)))
    monkeypatch.setattr(users, "_failures", {})
    return sent


def token(body, kind):
    return re.search(rf"https://id\.example\.test/#{kind}=([\w-]+)", body).group(1)


def test_a_new_account_confirms_its_email_first(signed_out, outbox):
    assert sign_up(signed_out) == {"user": None, "verify": True}
    login = {"username": SIGNUP["username"], "password": SIGNUP["password"]}
    assert signed_out.get("/v1/profiles").status_code == 401
    assert signed_out.post("/v1/auth/login", json=login).status_code == 403  # and a new link is sent
    first, second = token(outbox[0][1], "verify"), token(outbox[1][1], "verify")
    assert signed_out.post("/v1/auth/verify", json={"token": first}).status_code == 422  # replaced by the newer one
    assert signed_out.post("/v1/auth/verify", json={"token": second}).status_code == 200
    assert signed_out.post("/v1/auth/verify", json={"token": second}).status_code == 422  # once only
    assert signed_out.post("/v1/auth/login", json=login).status_code == 200


def test_a_forgotten_password_is_reset_by_email(signed_out, outbox):
    sign_up(signed_out)
    ask = lambda name: signed_out.post("/v1/auth/forgot", json={"username": name})
    assert ask("nobody@example.com").json() == ask(SIGNUP["username"]).json() == {"sent": True}
    link = token(outbox[-1][1], "reset")
    assert [to for to, _ in outbox] == [SIGNUP["username"]] * 2
    reset = lambda password: signed_out.post("/v1/auth/reset", json={"token": link, "password": password})
    assert reset("short").status_code == 422
    assert reset("An0ther-pass-9").status_code == 200
    assert reset("Y3t-another-pass").status_code == 422
    res = signed_out.post("/v1/auth/login", json={"username": SIGNUP["username"], "password": "An0ther-pass-9"})
    assert res.status_code == 200  # the reset also confirmed the address


def test_email_features_are_off_until_set_up(signed_out):
    assert signed_out.get("/v1/auth/config").json()["reset_enabled"] is False
    assert signed_out.post("/v1/auth/forgot", json={"username": "a@b.com"}).status_code == 403
    assert sign_up(signed_out)["user"]
