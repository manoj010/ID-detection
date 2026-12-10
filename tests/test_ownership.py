"""A user sees and changes only their own APIs, checks and customers."""

import pytest

from tests.conftest import png, upload_check
from tests.test_users import sign_in, signed_out  # noqa: F401  (fixture)

PASSWORD = "password-123"


def as_user(client, name):
    client.cookies.clear()
    assert sign_in(client, name, PASSWORD).status_code == 200


def as_admin(client):
    client.cookies.clear()
    assert sign_in(client).status_code == 200


@pytest.fixture
def two_users(signed_out):  # noqa: F811
    """sita and ram, each with a "KYC" API and one check; the admin has one check too."""
    client = signed_out
    as_admin(client)
    admin_check = upload_check(client, color=(1, 2, 3), external_ref="cust-1").json()
    for name in ("sita", "ram"):
        assert client.post("/v1/users", json={"username": name, "password": PASSWORD}).status_code == 201
    made = {}
    for name, color in (("sita", (10, 0, 0)), ("ram", (0, 10, 0))):
        as_user(client, name)
        api = client.post("/v1/profiles", json={"name": "KYC", "preset": "kyc"}).json()
        check = upload_check(client, color=color, external_ref="cust-1").json()
        key = client.post(f"/v1/profiles/{api['slug']}/keys", json={}).json()
        made[name] = {"slug": api["slug"], "check": check["id"], "key": key["key"]}
    return client, made, admin_check["id"]


def test_a_taken_slug_gets_the_username(two_users):
    _, made, _ = two_users
    assert made["sita"]["slug"] == "kyc"
    assert made["ram"]["slug"] == "kyc-ram"


def test_a_user_sees_only_their_own(two_users):
    client, made, admin_check = two_users
    as_user(client, "ram")
    other = made["sita"]
    assert [p["slug"] for p in client.get("/v1/profiles").json()["items"]] == ["kyc-ram"]
    assert [c["id"] for c in client.get("/v1/checks").json()["items"]] == [made["ram"]["check"]]
    assert client.get("/v1/checks?profile=kyc").json()["total"] == 0
    assert [c["profile"] for c in client.get("/v1/customers").json()["items"]] == ["kyc-ram"]
    assert client.get("/v1/customers/cust-1").json()["profile"] == "kyc-ram"
    assert client.get("/v1/customers/cust-1?profile=kyc").status_code == 404
    for check_id in (other["check"], admin_check):
        for path in ("", "/image", "/face"):
            assert client.get(f"/v1/checks/{check_id}{path}").status_code == 404, path
        assert client.delete(f"/v1/checks/{check_id}").status_code == 404
        assert client.post(f"/v1/checks/{check_id}/rerun", json={}).status_code == 404
        review = {"label": "fake", "doc_type": "citizenship_front"}
        assert client.post(f"/v1/checks/{check_id}/review", json=review).status_code == 404
    for slug in ("kyc", "default"):
        assert client.get(f"/v1/profiles/{slug}").status_code == 404
        assert client.put(f"/v1/profiles/{slug}", json={"name": "mine now"}).status_code == 404
        assert client.delete(f"/v1/profiles/{slug}").status_code == 404
        assert client.get(f"/v1/profiles/{slug}/keys").status_code == 404
        assert client.post(f"/v1/profiles/{slug}/keys", json={}).status_code == 404
    refused = upload_check(client, color=(5, 5, 5), profile="kyc")
    assert refused.status_code == 422


def test_the_admin_sees_everything_and_who_owns_it(two_users):
    client, _, _ = two_users
    as_admin(client)
    assert client.get("/v1/checks").json()["total"] == 3
    owners = {p["slug"]: p["owner"] for p in client.get("/v1/profiles").json()["items"]}
    assert owners == {"default": None, "kyc": "sita", "kyc-ram": "ram"}


def test_a_user_without_an_api_cannot_check(signed_out):  # noqa: F811
    as_admin(signed_out)
    signed_out.post("/v1/users", json={"username": "hari", "password": PASSWORD})
    as_user(signed_out, "hari")
    assert upload_check(signed_out).status_code == 422
    assert signed_out.get("/v1/checks").json()["total"] == 0


def test_a_key_still_sees_only_its_api(two_users):
    client, made, _ = two_users
    client.cookies.clear()
    key = {"X-API-Key": made["sita"]["key"]}
    assert [c["id"] for c in client.get("/v1/checks", headers=key).json()["items"]] == [made["sita"]["check"]]
    assert client.get("/v1/profiles", headers=key).status_code == 403


def test_a_users_review_needs_approval_before_training(two_users):
    client, made, _ = two_users
    check = made["sita"]["check"]
    decision = {"label": "fake", "doc_type": "citizenship_front"}
    samples = lambda: client.get("/v1/training/samples").json()["items"]  # noqa: E731

    as_user(client, "sita")
    review = client.post(f"/v1/checks/{check}/review", json=decision).json()["review"]
    assert review["training_status"] == "pending" and review["training_sample_id"] is None
    assert client.post(f"/v1/checks/{check}/training/reject").status_code == 403

    as_admin(client)
    assert samples() == []
    assert [c["id"] for c in client.get("/v1/checks?training_status=pending").json()["items"]] == [check]
    review = client.post(f"/v1/checks/{check}/review", json=decision).json()["review"]
    assert review["training_status"] == "approved" and review["training_sample_id"]
    assert len(samples()) == 1

    as_user(client, "sita")  # changing their mind takes it out of the training set until approved again
    client.post(f"/v1/checks/{check}/review", json={"label": "real", "doc_type": "citizenship_front"})
    as_admin(client)
    assert samples() == []
    assert client.post(f"/v1/checks/{check}/training/reject").json()["review"]["training_status"] == "rejected"
    assert samples() == []


def test_a_user_with_apis_cannot_be_deleted(two_users):
    client, _, _ = two_users
    as_admin(client)
    sita = next(u["id"] for u in client.get("/v1/users").json()["items"] if u["username"] == "sita")
    assert client.delete(f"/v1/users/{sita}").status_code == 409
