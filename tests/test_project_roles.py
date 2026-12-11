"""Roles inside a project, and the instructions and rules of one project."""

import pytest

from tests.conftest import upload_check
from tests.test_ownership import as_admin, as_user, two_users  # noqa: F401  (fixture)
from tests.test_users import signed_out  # noqa: F401  (fixture)

INSTRUCTION = {"kind": "prompt", "name": "Round seal", "text": "The seal must be round."}


def set_role(client, role):
    as_admin(client)
    assert client.put("/v1/profiles/kyc", json={"access_users": ["sita"], "access_roles": {"sita": role}}).status_code == 200
    as_user(client, "sita")


def test_viewer_can_only_look(two_users):
    client, made, _ = two_users
    set_role(client, "viewer")
    check = made["sita"]["check"]
    assert client.get(f"/v1/checks/{check}").status_code == 200
    assert upload_check(client, color=(5, 5, 5)).status_code == 403
    assert client.post(f"/v1/checks/{check}/review", json={"label": "real", "doc_type": "citizenship"}).status_code == 403
    assert client.delete(f"/v1/checks/{check}").status_code == 403
    assert client.post("/v1/profiles/kyc/keys", json={}).status_code == 403


def test_reviewer_runs_and_decides_but_does_not_manage(two_users):
    client, made, _ = two_users
    set_role(client, "reviewer")
    check = made["sita"]["check"]
    assert upload_check(client, color=(5, 5, 5)).status_code == 201
    assert client.post(f"/v1/checks/{check}/review", json={"label": "real", "doc_type": "citizenship"}).status_code == 200
    assert client.delete(f"/v1/checks/{check}").status_code == 403
    assert client.post("/v1/profiles/kyc/keys", json={}).status_code == 403
    assert client.post("/v1/profiles/kyc/rules", json=INSTRUCTION).status_code == 403
    assert client.get("/v1/profiles").json()["items"][0]["role"] == "reviewer"


def test_saving_access_keeps_roles_and_refuses_unknown_ones(two_users):
    client, _, _ = two_users
    set_role(client, "viewer")
    as_admin(client)
    assert client.put("/v1/profiles/kyc", json={"access_users": ["sita"]}).json()["access_roles"] == {"sita": "viewer"}
    assert client.put("/v1/profiles/kyc", json={"access_users": ["sita"], "access_roles": {"sita": "boss"}}).status_code == 422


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
    assert client.put("/v1/profiles/kyc", json={"access_users": ["sita"]}).status_code == 403
    assert client.put("/v1/profiles/kyc", json={"name": "Mine"}).status_code == 403
    assert client.put("/v1/profiles/kyc-ram", json={"overrides": {}}).status_code == 404
    for role in ("reviewer", "viewer"):
        set_role(client, role)
        assert client.put("/v1/profiles/kyc", json={"overrides": {}}).status_code == 403


def test_result_names_the_rules_that_passed_and_failed(two_users, engines):
    client, _, _ = two_users
    as_user(client, "sita")
    client.post("/v1/profiles/kyc/rules", json={"name": "Long number", "field": "document_number",
                                                "op": "min_length", "pattern": "6", "severity": "fail"})
    engines.docshield.result["fields"] = {"full_name_en": "Ram Bahadur", "document_number": "123"}
    applied = {r["name"]: r for r in upload_check(client, color=(31, 0, 0)).json()["rules"]["fields"]["applied"]}
    assert applied["Long number"]["ok"] is False and applied["Long number"]["own"] is True
    assert any(r["ok"] for r in applied.values())
