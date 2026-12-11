"""Full project access for assigned users, and collision-free sharing across users."""

from tests.conftest import png, upload_check
from tests.test_ownership import as_admin, as_user, two_users  # noqa: F401  (fixture)
from tests.test_users import signed_out  # noqa: F811, F401  (fixture)

INSTRUCTION = {"kind": "prompt", "name": "Round seal", "text": "The seal must be round."}


def test_assigned_user_gets_full_project_features_except_admin_actions(two_users):
    client, made, _ = two_users
    as_user(client, "sita")
    check = made["sita"]["check"]
    assert upload_check(client, color=(5, 5, 5)).status_code == 201
    assert client.post(f"/v1/checks/{check}/review", json={"label": "real", "doc_type": "citizenship"}).status_code == 200
    assert client.post("/v1/profiles/kyc/rules", json=INSTRUCTION).status_code == 201
    key = client.post("/v1/profiles/kyc/keys", json={"label": "prod"}).json()
    assert key["created_by"] == "sita"
    assert client.delete(f"/v1/checks/{check}").status_code == 200
    assert client.put("/v1/profiles/kyc", json={"overrides": {"confidence": {"docshield": False}}}).status_code == 200
    # Renaming, deleting, or changing who has access remain superadmin-only
    assert client.put("/v1/profiles/kyc", json={"access_users": ["sita"]}).status_code == 403
    assert client.put("/v1/profiles/kyc", json={"name": "Mine"}).status_code == 403
    assert client.delete("/v1/profiles/kyc").status_code == 403


def test_user_instruction_applies_at_once_and_stays_in_its_project(two_users, engines):
    client, _, _ = two_users
    as_user(client, "sita")
    assert client.post("/v1/profiles/kyc/rules", json=INSTRUCTION).status_code == 201
    done = upload_check(client, color=(22, 0, 0)).json()
    assert done["rules"]["instructions"] == ["Round seal"]
    as_user(client, "ram")
    upload_check(client, color=(23, 0, 0))
    assert not engines.docshield.instructions


def test_owner_changes_every_rule_of_their_project_and_nothing_else(two_users):
    client, _, _ = two_users
    as_admin(client)
    theirs = client.post("/v1/profiles/kyc-ram/rules", json={"name": "Ram rule", "field": "document_number",
                                                             "op": "min_length", "pattern": "4"}).json()["rule"]["id"]
    admins = client.post("/v1/profiles/kyc/rules", json={"name": "Admin rule", "field": "document_number",
                                                         "op": "min_length", "pattern": "4"}).json()["rule"]["id"]
    as_user(client, "sita")
    loosened = {"confidence": {"docshield": False}, "rules": {"min_age_at_issue": {"enabled": False}}}
    saved = client.put("/v1/profiles/kyc", json={"overrides": loosened})
    assert saved.status_code == 200, saved.text
    assert not next(r for r in saved.json()["rules"] if r["key"] == "min_age_at_issue")["enabled"]
    assert client.delete(f"/v1/profiles/kyc/rules/{admins}").status_code == 200
    assert client.put("/v1/profiles/kyc", json={"overrides": {"rules": {theirs: {"enabled": True}}}}).status_code == 422
    assert client.put("/v1/profiles/kyc-ram", json={"overrides": {}}).status_code == 404


def test_shared_project_isolates_keys_billing_stats_and_revocation(signed_out):  # noqa: F811
    client = signed_out
    as_admin(client)
    plan_a = client.post("/v1/plans", json={"name": "Plan A", "monthly_checks": 1}).json()["id"]
    plan_b = client.post("/v1/plans", json={"name": "Plan B", "monthly_checks": 5}).json()["id"]
    client.post("/v1/users", json={"username": "alice", "password": "password-123", "plan_id": plan_a})
    client.post("/v1/users", json={"username": "bob", "password": "password-123", "plan_id": plan_b})
    client.post("/v1/profiles", json={"name": "Shared KYC", "slug": "shared-kyc", "access_users": ["alice", "bob"]})

    # Each user creates their own key (even with the same label) without seeing or touching the other's key
    as_user(client, "alice")
    alice_key = client.post("/v1/profiles/shared-kyc/keys", json={"label": "production"}).json()
    assert client.get("/v1/stats").json()["usage"]["apis"] == 1

    as_user(client, "bob")
    bob_key = client.post("/v1/profiles/shared-kyc/keys", json={"label": "production"}).json()
    assert client.get("/v1/stats").json()["usage"]["apis"] == 1
    assert [k["id"] for k in client.get("/v1/profiles/shared-kyc/keys").json()["items"]] == [bob_key["id"]]
    assert client.patch(f"/v1/profiles/shared-kyc/keys/{alice_key['id']}", json={"label": "hijack"}).status_code == 404
    assert client.delete(f"/v1/profiles/shared-kyc/keys/{alice_key['id']}").status_code == 404
    assert next(p for p in client.get("/v1/profiles").json()["items"] if p["slug"] == "shared-kyc")["keys"] == 1

    # Superadmin sees both keys and who created each
    as_admin(client)
    all_keys = client.get("/v1/profiles/shared-kyc/keys").json()["items"]
    assert {(k["id"], k["created_by"]) for k in all_keys} == {(alice_key["id"], "alice"), (bob_key["id"], "bob")}

    # Bob's key bills Bob's quota (5 checks), never colliding with Alice's quota (1 check)
    client.cookies.clear()
    for i in range(2):
        res = client.post("/v1/checks", headers={"X-API-Key": bob_key["key"]},
                          files={"image": ("a.png", png((10 + i, 0, 0)), "image/png")})
        assert res.status_code == 201
    as_user(client, "alice")
    assert client.get("/v1/auth/me").json()["user"]["used_this_month"] == 0
    as_user(client, "bob")
    assert client.get("/v1/auth/me").json()["user"]["used_this_month"] == 2

    # Unassigning bob immediately invalidates bob's key while alice's key keeps working
    as_admin(client)
    assert client.put("/v1/profiles/shared-kyc", json={"access_users": ["alice"]}).status_code == 200
    client.cookies.clear()
    assert client.post("/v1/checks", headers={"X-API-Key": bob_key["key"]},
                       files={"image": ("a.png", png((30, 0, 0)), "image/png")}).status_code == 401
    assert client.post("/v1/checks", headers={"X-API-Key": alice_key["key"]},
                       files={"image": ("a.png", png((31, 0, 0)), "image/png")}).status_code == 201

    # Re-sharing and deleting bob without with_data keeps shared-kyc alive and removes bob's keys
    as_admin(client)
    client.put("/v1/profiles/shared-kyc", json={"access_users": ["alice", "bob"]})
    bob_id = next(u["id"] for u in client.get("/v1/users").json()["items"] if u["username"] == "bob")
    assert client.delete(f"/v1/users/{bob_id}").status_code == 200
    assert [k["id"] for k in client.get("/v1/profiles/shared-kyc/keys").json()["items"]] == [alice_key["id"]]


def test_result_names_the_rules_that_passed_and_failed(two_users, engines):
    client, _, _ = two_users
    as_user(client, "sita")
    client.post("/v1/profiles/kyc/rules", json={"name": "Long number", "field": "document_number",
                                                "op": "min_length", "pattern": "6", "severity": "fail"})
    engines.docshield.result["fields"] = {"full_name_en": "Ram Bahadur", "document_number": "123"}
    applied = {r["name"]: r for r in upload_check(client, color=(31, 0, 0)).json()["rules"]["fields"]["applied"]}
    assert applied["Long number"]["ok"] is False and applied["Long number"]["own"] is True
    assert any(r["ok"] for r in applied.values())
