"""Templates: the super admin's starting points, copied into each new API."""

from tests.conftest import ADMIN
from tests.test_users import sign_in, signed_out  # noqa: F401  (fixture)


def test_a_new_installation_has_the_built_in_templates(client):
    assert [t["slug"] for t in client.get("/v1/templates", headers=ADMIN).json()["items"]] == ["insurance", "kyc", "relaxed"]


def test_an_api_keeps_its_copy_when_the_template_changes(client):
    made = client.post("/v1/templates", json={"name": "Bank", "preset": "kyc"})
    assert made.status_code == 201 and made.json()["confidence"]["docshield"]["value"] == 90
    client.post("/v1/profiles", json={"name": "Mine", "preset": "bank"})
    client.put("/v1/templates/bank", json={"overrides": {"confidence": {"docshield": 60}}})
    assert client.get("/v1/profiles/mine").json()["confidence"]["docshield"]["value"] == 90
    client.post("/v1/profiles", json={"name": "Later", "preset": "bank"})
    assert client.get("/v1/profiles/later").json()["confidence"]["docshield"]["value"] == 60
    assert client.delete("/v1/templates/bank").status_code == 200
    assert client.get("/v1/profiles/mine").status_code == 200
    assert client.post("/v1/profiles", json={"name": "Gone", "preset": "bank"}).status_code == 422


def test_a_template_takes_no_secret_and_drops_deleted_rules(client):
    assert client.put("/v1/templates/kyc", json={"overrides": {"callback_secret": "s3cret"}}).status_code == 422
    rule = client.post("/v1/rules", json={"name": "No digits", "kind": "field", "field": "full_name_en", "op": "not_matches",
                                          "pattern": "[0-9]", "text": "digits in a name", "enabled": False}).json()
    client.put("/v1/templates/kyc", json={"overrides": {"rules": {rule["id"]: {"enabled": True}}}})
    client.delete(f"/v1/rules/{rule['id']}")
    assert client.post("/v1/profiles", json={"name": "After", "preset": "kyc"}).status_code == 201


def test_users_can_use_templates_but_not_change_them(signed_out):  # noqa: F811
    sign_in(signed_out)
    signed_out.post("/v1/users", json={"username": "sita", "password": "password-123"})
    sign_in(signed_out, "sita", "password-123")
    assert "kyc" in signed_out.get("/v1/profiles/presets").json()
    assert signed_out.get("/v1/templates").status_code == 403
    assert signed_out.put("/v1/templates/kyc", json={"name": "x"}).status_code == 403
