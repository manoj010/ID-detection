"""Admin-set rules: defaults, API, prompt injection and field tests."""

from tests.conftest import CLIENT, upload_check


def rules(client, **params):
    return client.get("/v1/rules", headers=CLIENT, params=params).json()["items"]


def test_defaults_are_seeded_and_cannot_be_deleted(client):
    items = rules(client)
    keys = {r["key"] for r in items}
    assert {"names_are_names", "no_placeholder_values", "citizenship_layout"} <= keys
    default = next(r for r in items if r["key"] == "names_are_names")
    assert client.delete(f"/v1/rules/{default['id']}", headers=CLIENT).status_code == 409
    off = client.patch(f"/v1/rules/{default['id']}", headers=CLIENT, json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False


def test_doc_type_filter(client):
    keys = {r["key"] for r in rules(client, doc_type="citizenship_front")}
    assert "citizenship_layout" in keys
    assert "citizenship_layout" not in {r["key"] for r in rules(client, doc_type="passport")}


def test_create_validates(client):
    bad = [
        {"name": "x", "kind": "prompt", "text": ""},
        {"name": "x", "kind": "field", "field": "nope", "op": "required"},
        {"name": "x", "kind": "field", "field": "full_name_en", "op": "matches"},
        {"name": "x", "kind": "field", "field": "full_name_en", "op": "matches", "pattern": "(["},
        {"name": "x", "kind": "field", "field": "full_name_en", "op": "min_length", "pattern": "abc"},
    ]
    for body in bad:
        assert client.post("/v1/rules", headers=CLIENT, json=body).status_code == 422, body
    ok = client.post("/v1/rules", headers=CLIENT, json={"name": "My rule", "kind": "prompt", "text": "Seal must be round."})
    assert ok.status_code == 201
    assert client.delete(f"/v1/rules/{ok.json()['id']}", headers=CLIENT).status_code == 204


def test_prompt_rules_reach_docshield_and_preview(client, engines):
    client.post("/v1/rules", headers=CLIENT, json={"name": "Seal", "kind": "prompt", "doc_type": "citizenship", "text": "The seal must be round."})
    upload_check(client, doc_type="citizenship_front")
    texts = [i["text"] for i in engines.docshield.instructions]
    assert "The seal must be round." in texts
    upload_check(client, color=(5, 5, 200), doc_type="passport")
    assert "The seal must be round." not in [i["text"] for i in engines.docshield.instructions]
    preview = client.get("/v1/rules/prompt-preview", headers=CLIENT, params={"doc_type": "citizenship_front"}).json()
    assert "1. " in preview["prompt"] and "The seal must be round." in preview["prompt"]


def test_disabled_prompt_rule_is_not_sent(client, engines):
    for r in rules(client):
        if r["kind"] == "prompt":
            client.patch(f"/v1/rules/{r['id']}", headers=CLIENT, json={"enabled": False})
    upload_check(client)
    assert engines.docshield.instructions == []


def test_placeholder_number_flags_a_card_docshield_called_real(client, engines):
    engines.docshield.result["fields"] = {
        "full_name_en": "Prabin Bhattarai", "other_numbers": ["01-000000000 (0000000000)"],
    }
    body = upload_check(client, doc_type="citizenship_front").json()
    assert body["verdict"] == "suspected_fake"
    assert "no_placeholder_values" in body["flag_reasons"]
    assert "instructions" in body["rules"]


def test_custom_field_rule(client, engines):
    client.post("/v1/rules", headers=CLIENT, json={
        "name": "Passport number shape", "kind": "field", "field": "foreign_passport_number",
        "op": "matches", "pattern": r"^[A-Z]{0,2}\d{8,9}$", "severity": "warn", "text": "Passport number has the wrong shape.",
    })
    engines.docshield.result["fields"] = {"full_name_en": "A B", "foreign_passport_number": "12-AB"}
    body = upload_check(client).json()
    assert body["verdict"] == "inconclusive"
    assert any("wrong shape" in i["detail"] for i in body["rules"]["fields"]["issues"])


def test_names_with_digits_and_try_endpoint(client):
    res = client.post("/v1/rules/try", headers=CLIENT, json={"fields": {"full_name_en": "John 4 Smith", "father_name": "Ram"}}).json()
    assert [i["code"] for i in res["issues"]] == ["names_no_digits"]
    clean = client.post("/v1/rules/try", headers=CLIENT, json={"fields": {"full_name_en": "John Smith", "document_number": "528491036"}}).json()
    assert clean["issues"] == []


def test_placeholder_detection():
    from app.services.instructions import is_placeholder
    for v in ("0000000000", "01-000000000 (0000000000)", "1111111111", "123456789", "SAMPLE", "XXXX-1", "०००००००००"):
        assert is_placeholder(v), v
    for v in ("528491036", "32-01-80-00543", "Prabin Bhattarai", "2043-04-12"):
        assert not is_placeholder(v), v


def test_confidence_defaults_and_low_confidence_needs_review(client, engines):
    items = client.get("/v1/rules/confidence", headers=CLIENT).json()["items"]
    assert {i["module"]: i["min_confidence"] for i in items} == {"docshield": 80, "docuguard": 80, "face": 80}
    assert upload_check(client).json()["verdict"] == "likely_real"  # 90 / 80 / 90 are all at or above the bar

    engines.docshield.result["confidence"] = 70
    body = upload_check(client, color=(9, 9, 9)).json()
    assert body["verdict"] == "inconclusive" and body["flagged"] is True
    assert "low_confidence_docshield" in body["flag_reasons"]

    # lower the bar and the same answer is trusted
    r = client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 60})
    assert r.status_code == 200
    assert upload_check(client, color=(8, 8, 8)).json()["verdict"] == "likely_real"
    # switched off = no bar
    client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 99, "enabled": False})
    assert upload_check(client, color=(7, 7, 7)).json()["verdict"] == "likely_real"


def test_confidence_validation(client):
    assert client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 150}).status_code == 422
    assert client.put("/v1/rules/confidence/nope", headers=CLIENT, json={"min_confidence": 50}).status_code == 404


def test_docuguard_low_confidence(client, engines):
    client.put("/v1/rules/confidence/docuguard", headers=CLIENT, json={"min_confidence": 85})
    body = upload_check(client).json()  # the fake DocuGuard says real at 80%
    assert "low_confidence_docuguard" in body["flag_reasons"]


def test_confidence_defaults_and_low_confidence_needs_review(client, engines):
    items = client.get("/v1/rules/confidence", headers=CLIENT).json()["items"]
    assert {i["module"]: i["min_confidence"] for i in items} == {"docshield": 80, "docuguard": 80, "face": 80}
    assert upload_check(client).json()["verdict"] == "likely_real"  # 90 / 80 / 90 are all at or above the bar

    engines.docshield.result["confidence"] = 70
    body = upload_check(client, color=(9, 9, 9)).json()
    assert body["verdict"] == "inconclusive" and body["flagged"] is True
    assert "low_confidence_docshield" in body["flag_reasons"]

    # lower the bar and the same answer is trusted
    r = client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 60})
    assert r.status_code == 200
    assert upload_check(client, color=(8, 8, 8)).json()["verdict"] == "likely_real"
    # switched off = no bar
    client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 99, "enabled": False})
    assert upload_check(client, color=(7, 7, 7)).json()["verdict"] == "likely_real"


def test_confidence_validation(client):
    assert client.put("/v1/rules/confidence/docshield", headers=CLIENT, json={"min_confidence": 150}).status_code == 422
    assert client.put("/v1/rules/confidence/nope", headers=CLIENT, json={"min_confidence": 50}).status_code == 404


def test_docuguard_low_confidence(client, engines):
    client.put("/v1/rules/confidence/docuguard", headers=CLIENT, json={"min_confidence": 85})
    body = upload_check(client).json()  # the fake DocuGuard says real at 80%
    assert "low_confidence_docuguard" in body["flag_reasons"]


# ── date rules: B.S. <-> A.D., minimum age ──────────────────────────────────

def test_bs_calendar_matches_known_dates():
    from datetime import date
    from app.rules.bs_calendar import ad_to_bs, bs_text_to_ad, parse_bs
    assert bs_text_to_ad("2058-10-04") == date(2002, 1, 17)          # the National ID sample
    assert bs_text_to_ad("2043-04-12") == date(1986, 7, 27)          # the citizenship sample
    assert bs_text_to_ad("२०५८/१०/०४") == date(2002, 1, 17)           # Devanagari digits, other separator
    assert bs_text_to_ad("04-10-2058") == date(2002, 1, 17)          # day first
    assert ad_to_bs(date(2002, 1, 17)) == (2058, 10, 4)
    assert parse_bs("२०५६-९०-०४") is None and parse_bs("2058-13-01") is None and parse_bs("") is None
    assert bs_text_to_ad("1990-01-01") is None                        # outside the table: no guess


def date_issues(client, fields, doc_type="national_id_front"):
    res = client.post("/v1/rules/try", headers=CLIENT, json={"doc_type": doc_type, "fields": fields}).json()
    return {i["code"]: i for i in res["issues"]}


def test_bs_and_ad_must_match(client):
    ok = {"date_of_birth_bs": "2058-10-04", "date_of_birth_ad": "2002-01-17", "issue_date_ad": "2022-11-01"}
    assert date_issues(client, ok) == {}
    bad = date_issues(client, {**ok, "date_of_birth_ad": "2002-01-18"})
    assert bad["dob_bs_ad_match"]["severity"] == "fail"
    assert "2002-01-17" in bad["dob_bs_ad_match"]["detail"]
    assert "issue_bs_ad_match" in date_issues(client, {"issue_date_bs": "2079-07-16", "issue_date_ad": "2023-11-01"})
    # a B.S. date that cannot be read is not judged (the reader often misreads Devanagari digits)
    assert date_issues(client, {"date_of_birth_bs": "२०५६-९०-०४", "date_of_birth_ad": "2002-01-17"}) == {}
    # a B.S. year outside the calendar (the reader wrote 1980 for 2043) cannot match the printed A.D. date
    wrong = date_issues(client, {"date_of_birth_bs": "१९८० पौष २३", "date_of_birth_ad": "1986-07-27"})
    assert "dob_bs_ad_match" in wrong and "1980" in wrong["dob_bs_ad_match"]["detail"]


def test_minimum_age_at_issue(client):
    young = date_issues(client, {"date_of_birth_ad": "2010-05-01", "issue_date_ad": "2022-11-01"})
    assert young["min_age_at_issue"]["severity"] == "fail" and "12" in young["min_age_at_issue"]["detail"]
    assert date_issues(client, {"date_of_birth_ad": "2002-01-17", "issue_date_ad": "2022-11-01"}) == {}
    # exactly 16 is fine; the day before the 16th birthday is not
    assert date_issues(client, {"date_of_birth_ad": "2006-11-01", "issue_date_ad": "2022-11-01"}) == {}
    assert "min_age_at_issue" in date_issues(client, {"date_of_birth_ad": "2006-11-02", "issue_date_ad": "2022-11-01"})
    # works from B.S. dates alone
    assert "min_age_at_issue" in date_issues(client, {"date_of_birth_bs": "2068-01-01", "issue_date_ad": "2022-11-01"})


def test_minimum_age_is_changeable(client):
    rule = next(r for r in rules(client) if r["key"] == "min_age_at_issue")
    client.patch(f"/v1/rules/{rule['id']}", headers=CLIENT, json={"pattern": "18"})
    assert "min_age_at_issue" in date_issues(client, {"date_of_birth_ad": "2006-01-01", "issue_date_ad": "2022-11-01"})
    client.patch(f"/v1/rules/{rule['id']}", headers=CLIENT, json={"pattern": "abc"})  # rejected, value kept
    assert client.patch(f"/v1/rules/{rule['id']}", headers=CLIENT, json={"pattern": "abc"}).status_code == 422


def test_date_rule_in_a_check_flags_it(client, engines):
    engines.docshield.result["fields"] = {"full_name_en": "Ram Sharma", "date_of_birth_bs": "2058-10-04",
                                          "date_of_birth_ad": "2001-01-17", "issue_date_ad": "2022-11-01"}
    body = upload_check(client, doc_type="national_id_front").json()
    assert body["verdict"] == "suspected_fake" and "dob_bs_ad_match" in body["flag_reasons"]


def test_low_confidence_fake_goes_to_review_not_fake(client, engines):
    engines.docuguard.verdict = "fake"          # the fake DocuGuard answers fake at 80%
    assert upload_check(client).json()["verdict"] == "suspected_fake"
    client.put("/v1/rules/confidence/docuguard", headers=CLIENT, json={"min_confidence": 90})
    body = upload_check(client, color=(4, 4, 4)).json()
    assert body["verdict"] == "inconclusive" and body["flagged"] is True
    assert "docuguard_fake" not in body["flag_reasons"] and "low_confidence_docuguard" in body["flag_reasons"]


def test_prompt_defaults_ship_off_and_field_tests_on(client):
    items = rules(client)
    assert items and all(not r["enabled"] for r in items if r["kind"] == "prompt" and r["builtin"])
    assert all(r["enabled"] for r in items if r["kind"] == "field" and r["builtin"])


def test_restore_defaults(client):
    items = rules(client)
    prompt = next(r for r in items if r["key"] == "names_are_names")
    field = next(r for r in items if r["key"] == "no_placeholder_values")
    client.patch(f"/v1/rules/{prompt['id']}", headers=CLIENT, json={"enabled": True, "text": "changed"})
    client.patch(f"/v1/rules/{field['id']}", headers=CLIENT, json={"enabled": False, "severity": "note"})
    custom = client.post("/v1/rules", headers=CLIENT, json={"name": "Mine", "kind": "prompt", "text": "x"}).json()
    assert client.post("/v1/rules/reset-defaults", headers=CLIENT).json()["reset"] >= 9
    after = {r["key"]: r for r in rules(client) if r["key"]}
    assert after["names_are_names"]["enabled"] is False and after["names_are_names"]["text"] == prompt["text"]
    assert after["no_placeholder_values"]["enabled"] is True and after["no_placeholder_values"]["severity"] == "fail"
    assert any(r["id"] == custom["id"] for r in rules(client))  # your own rule is untouched
