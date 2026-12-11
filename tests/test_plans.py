"""Plans, limits, the request log, forced password change and sign-up."""

from datetime import datetime, timedelta

import pytest

from app.services import usage

from app.config import get_settings
from app.db import session_factory
from app.models import utcnow
from app.services import users as svc
from tests.conftest import png, upload_check
from tests.test_users import sign_in, signed_out  # noqa: F401  (fixture)

PASSWORD = "password-123"


@pytest.fixture
def admin(signed_out):  # noqa: F811
    sign_in(signed_out)
    return signed_out


def make_user(client, name, **plan):
    pid = client.post("/v1/plans", json={"name": f"plan-{name}", **plan}).json()["id"]
    assert client.post("/v1/users", json={"username": name, "password": PASSWORD, "plan_id": pid}).status_code == 201
    return pid


def as_user(client, name):
    client.cookies.clear()
    assert sign_in(client, name, PASSWORD).status_code == 200


def used(client):
    return client.get("/v1/auth/me").json()["user"]["used_this_month"]


def test_the_monthly_limit_stops_checks_and_deleting_gives_nothing_back(admin):
    make_user(admin, "sita", monthly_checks=2, max_apis=1)
    assert admin.post("/v1/profiles", json={"name": "KYC", "slug": "kyc-sita", "access_users": ["sita"]}).status_code == 201
    as_user(admin, "sita")
    assert admin.post("/v1/profiles", json={"name": "Second"}).status_code == 403
    first = upload_check(admin, color=(1, 0, 0)).json()["id"]
    assert admin.post("/v1/checks", files={"image": ("x.png", b"not an image", "image/png")}).status_code == 422
    assert used(admin) == 1  # a refused call costs nothing
    assert upload_check(admin, color=(2, 0, 0)).status_code == 201
    admin.delete(f"/v1/checks/{first}")
    refused = upload_check(admin, color=(3, 0, 0))
    assert refused.status_code == 429 and "2 of 2" in refused.json()["detail"]
    assert used(admin) == 2


def test_a_key_is_limited_like_its_owner_and_editing_a_plan_changes_nobody(admin):
    pid = make_user(admin, "ram", monthly_checks=1)
    assert admin.post("/v1/profiles", json={"name": "Bank", "slug": "bank", "access_users": ["ram"]}).status_code == 201
    as_user(admin, "ram")
    key = admin.post("/v1/profiles/bank/keys", json={}).json()["key"]
    admin.cookies.clear()
    sign_in(admin)
    admin.put(f"/v1/plans/{pid}", json={"name": "plan-ram", "monthly_checks": 100})
    admin.cookies.clear()

    def send(colour):
        return admin.post("/v1/checks", headers={"X-API-Key": key}, files={"image": ("a.png", png(colour), "image/png")})

    assert send((9, 0, 0)).status_code == 201
    assert send((8, 0, 0)).status_code == 429


def test_an_ended_plan_refuses_checks(admin):
    make_user(admin, "hari", trial_days=1)
    assert admin.post("/v1/profiles", json={"name": "KYC", "slug": "kyc-hari", "access_users": ["hari"]}).status_code == 201
    with session_factory()() as db:
        svc.by_name(db, "hari").expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    as_user(admin, "hari")
    assert upload_check(admin).status_code == 403


def test_a_made_password_must_be_changed_first(admin):
    password = admin.post("/v1/users", json={"username": "gita", "must_change_password": True}).json()["temporary_password"]
    admin.cookies.clear()
    sign_in(admin, "gita", password)
    assert admin.get("/v1/checks").status_code == 403
    changed = admin.post("/v1/auth/password", json={"current_password": password, "new_password": PASSWORD})
    assert changed.status_code == 200
    assert admin.get("/v1/checks").status_code == 200


SIGNUP = {"username": "new@example.com", "password": PASSWORD, "password_confirmation": PASSWORD, "full_name": "New Person",
          "company": "Himal Insurance", "phone": "+977 9800000000", "industry": "Insurance"}


def test_sign_up_starts_a_trial_with_a_project_of_its_own(admin):
    admin.cookies.clear()
    config = admin.get("/v1/auth/config").json()
    assert config["signup_enabled"] and "Insurance" in config["industries"]
    made = admin.post("/v1/auth/signup", json=SIGNUP)
    assert made.status_code == 201, made.text
    user = made.json()["user"]
    assert (user["role"], user["company"], user["plan"], user["monthly_checks"]) == ("user", "Himal Insurance", "Free trial", 100)
    assert 6 <= (datetime.fromisoformat(user["expires_at"].rstrip("Z")) - utcnow()).days <= 7
    projects = admin.get("/v1/profiles").json()["items"]
    assert [(p["name"], p["role"]) for p in projects] == [("Himal Insurance", "owner")]
    assert upload_check(admin).status_code == 201
    assert admin.get("/v1/plans").status_code == 403


@pytest.mark.parametrize("change", [{"username": "not-an-email"}, {"password_confirmation": "different-123"},
                                    {"phone": "call me"}, {"industry": "Piracy"}, {"company": " "}])
def test_sign_up_checks_every_answer(admin, change):
    admin.cookies.clear()
    assert admin.post("/v1/auth/signup", json={**SIGNUP, **change}).status_code == 422
    assert admin.post("/v1/auth/signup", json=SIGNUP).status_code == 201  # nothing was left half made


def test_sign_up_takes_the_oldest_plan_for_a_week_and_can_be_switched_off(admin, monkeypatch):
    admin.post("/v1/plans", json={"name": "Starter", "monthly_checks": 5, "trial_days": 30})
    admin.cookies.clear()
    user = admin.post("/v1/auth/signup", json=SIGNUP).json()["user"]
    assert user["monthly_checks"] == 5
    assert (datetime.fromisoformat(user["expires_at"].rstrip("Z")) - utcnow()).days <= 7
    admin.cookies.clear()
    monkeypatch.setattr(get_settings(), "signup_enabled", False)
    assert admin.post("/v1/auth/signup", json={**SIGNUP, "username": "two@example.com"}).status_code == 403


def test_a_signed_up_user_cannot_point_callbacks_inside_the_network(admin):
    admin.cookies.clear()
    admin.post("/v1/auth/signup", json=SIGNUP)
    for url in ("http://127.0.0.1:8100/x", "http://10.0.0.5/x", "http://169.254.169.254/latest"):
        res = admin.post("/v1/checks", files={"image": ("a.png", png(), "image/png")}, data={"callback_url": url, "mode": "async"})
        assert res.status_code == 422, url


def test_limits_off_means_no_allowance(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "limits_enabled", False)
    monkeypatch.setattr(usage, "_refusal", lambda *a: pytest.fail("limits are off"))
    assert upload_check(client).status_code == 201
