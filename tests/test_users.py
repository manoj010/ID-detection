import pytest

from app.config import get_settings
from app.services import users as svc


@pytest.fixture
def signed_out(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_required", True)
    svc._failures.clear()
    return client


def sign_in(client, username="superadmin@example.com", password="password"):
    return client.post("/v1/auth/login", json={"username": username, "password": password})


def test_login_is_needed_and_the_superadmin_can_sign_in(signed_out):
    assert signed_out.get("/v1/checks").status_code == 401
    assert sign_in(signed_out, password="wrong").status_code == 401
    assert sign_in(signed_out).status_code == 200
    assert signed_out.get("/v1/checks").status_code == 200
    assert signed_out.get("/v1/auth/me").json()["default_password"] is True
    signed_out.post("/v1/auth/logout")
    assert signed_out.get("/v1/checks").status_code == 401


def test_changing_the_password(signed_out):
    sign_in(signed_out)

    def change(current, new):
        return signed_out.post("/v1/auth/password", json={"current_password": current, "new_password": new})

    assert change("wrong", "a-new-password").status_code == 422
    assert change("password", "short").status_code == 422
    assert change("password", "a-new-password").status_code == 200
    assert signed_out.get("/v1/auth/me").json()["default_password"] is False
    signed_out.post("/v1/auth/logout")
    assert sign_in(signed_out).status_code == 401
    assert sign_in(signed_out, password="a-new-password").status_code == 200


def test_a_user_cannot_change_settings_or_users(signed_out):
    sign_in(signed_out)
    made = signed_out.post("/v1/users", json={"username": "Sita", "password": "password-123"})
    assert made.status_code == 201 and made.json()["username"] == "sita"
    me = signed_out.get("/v1/auth/me").json()["user"]["id"]
    assert signed_out.delete(f"/v1/users/{me}").status_code == 409  # not yourself

    sign_in(signed_out, "sita", "password-123")
    assert signed_out.get("/v1/checks").status_code == 200
    for path in ("/v1/users", "/v1/settings", "/v1/rules", "/v1/data/summary"):
        assert signed_out.get(path).status_code == 403, path


def test_too_many_wrong_passwords(signed_out):
    for _ in range(svc.MAX_FAILURES):
        assert sign_in(signed_out, password="wrong").status_code == 401
    assert sign_in(signed_out).status_code == 429
