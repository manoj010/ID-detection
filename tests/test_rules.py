from datetime import date

from app.engines.docshield import _user_prompt
from app.rules import fields, mrz
from tests.conftest import ADMIN, upload_check

# ICAO 9303 specimen documents (valid check digits)
TD3 = ["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
       "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]
TD1 = ["I<UTOD231458907<<<<<<<<<<<<<<<",
       "7408122F1204159UTO<<<<<<<<<<<6",
       "ERIKSSON<<ANNA<MARIA<<<<<<<<<<"]


def test_mrz_td3_specimen_passes_and_parses():
    r = mrz.validate(TD3)
    assert r["status"] == "pass", r["checks"]
    p = r["parsed"]
    assert (p["surname"], p["given_names"], p["document_number"]) == ("ERIKSSON", "ANNA MARIA", "L898902C3")
    assert (p["birth_date"], p["expiry_date"], p["sex"]) == ("1974-08-12", "2012-04-15", "F")


def test_mrz_td1_specimen_passes():
    assert mrz.validate(TD1)["status"] == "pass"


def test_mrz_edited_birth_date_fails():
    edited = [TD3[0], TD3[1].replace("740812", "750812")]
    r = mrz.validate(edited)
    assert r["status"] == "fail" and r["failed"] == ["birth_date", "composite"]


def test_mrz_reader_noise_is_cleaned_and_short_lines_reported():
    assert mrz.validate([" " + TD3[0].lower() + " ", TD3[1].replace("<<<<<1", "<< <<<1")])["status"] == "pass"
    assert mrz.validate(["P<NPLSHORT<<LINE<<<<<<<<<<<<<<<", "ABC123<<<<<<<<<<<<<<<<<<<<<<<<"])["status"] == "unreadable"
    assert mrz.validate([])["status"] == "not_found"


def codes(result):
    return {(i["code"], i["severity"]) for i in result["issues"]}


def test_field_rules():
    today = date(2026, 12, 8)
    # tampered MRZ, printed number differs, expired
    r = fields.check({"mrz_lines": [TD3[0], TD3[1].replace("740812", "750812")], "document_number": "X1234567"},
                     "passport", today)
    assert {("mrz_checksum_failed", "fail"), ("mrz_mismatch", "fail"), ("document_expired", "warn"),
            ("foreign_document", "note")} <= codes(r)

    # the minimum age at issue is a rule in the Rules tab (see test_rules_api), not a fixed check
    r = fields.check({"date_of_birth_ad": "2000-05-01", "issue_date_ad": "2014-06-01"}, "citizenship_front", today)
    assert codes(r) == set()
    # only a B.S. birth date is printed: it is converted (2058-10-04 = 2002-01-17), so issuing before it fails
    assert ("issued_before_birth", "fail") in codes(
        fields.check({"date_of_birth_bs": "2058-10-04", "issue_date_ad": "2001-01-01"}, "national_id_front", today))

    assert ("issued_before_birth", "fail") in codes(
        fields.check({"date_of_birth_ad": "2000-05-01", "issue_date_ad": "1999-01-01"}, "national_id_front", today))
    assert ("implausible_birth_date", "warn") in codes(fields.check({"date_of_birth_ad": "2030-01-01"}, None, today))
    assert ("mrz_not_read", "note") in codes(fields.check({}, "passport", today))
    assert fields.check({"date_of_birth_ad": "1990-01-01", "issue_date_ad": "2010-01-01"}, "citizenship_front", today)["issues"] == []

    bad_bs = fields.check({"date_of_birth_bs": "2036-19-22"}, "national_id_front", today)
    assert ("invalid_date", "warn") in codes(bad_bs)
    assert "impossible month 19" in bad_bs["issues"][0]["detail"]
    bad_day = fields.check({"date_of_birth_bs": "2038-11-31"}, "national_id_front", today)
    assert ("invalid_date", "warn") in codes(bad_day) and "30 days" in bad_day["issues"][0]["detail"]
    bad_ad = fields.check({"date_of_birth_ad": "1982-19-05"}, "national_id_front", today)
    assert ("invalid_date", "warn") in codes(bad_ad) and "impossible month 19" in bad_ad["issues"][0]["detail"]
    bad_chars = fields.check({"date_of_birth_bs": "203d-99-22"}, "national_id_front", today)
    assert ("invalid_date", "warn") in codes(bad_chars)


def test_prompt_is_nepali_and_side_aware():
    p = _user_prompt(100, 80, "citizenship_back")
    assert "Bikram Sambat" in p and "citizenship certificate" in p and "BACK of the card" in p
    assert "NOT signs of forgery" in p
    assert "machine-readable lines" in _user_prompt(100, 80, "passport")
    assert "citizenship" not in _user_prompt(100, 80, None).split("Analyze this image")[0].lower().replace("nepali identity", "")


def test_tampered_passport_is_suspected_fake(client, engines):
    engines.docshield.result["fields"] = {"mrz_lines": [TD3[0], TD3[1].replace("740812", "750812")]}
    body = upload_check(client, doc_type="passport").json()
    assert engines.docshield.doc_type == "passport"
    assert body["verdict"] == "suspected_fake"
    assert "mrz_checksum_failed" in body["flag_reasons"]
    assert body["rules"]["fields"]["mrz"]["status"] == "fail"


def test_warning_only_is_inconclusive(client, engines):
    engines.docshield.result["fields"] = {"mrz_lines": TD3}  # valid but expired in 2012
    body = upload_check(client, doc_type="passport").json()
    assert body["verdict"] == "inconclusive" and body["flagged"] is True
    assert body["flag_reasons"] == ["document_expired"]
    assert "foreign_document" in body["notes"]


def test_duplicate_image_from_another_customer_is_flagged(client):
    first = upload_check(client, color=(9, 9, 9), external_ref="kyc-1").json()
    assert first["rules"]["duplicates"]["matches"] == []

    again_same_customer = upload_check(client, color=(9, 9, 9), external_ref="kyc-1").json()
    assert again_same_customer["verdict"] == "likely_real"
    assert again_same_customer["rules"]["duplicates"]["matches"][0]["check_id"] == first["id"]

    other_customer = upload_check(client, color=(9, 9, 9), external_ref="kyc-2").json()
    assert other_customer["verdict"] == "inconclusive"
    assert other_customer["flag_reasons"] == ["duplicate_image"]
    assert other_customer["rules"]["duplicates"]["other_customers"] == 2

    different = upload_check(client, color=(10, 9, 9), external_ref="kyc-3").json()
    assert different["rules"]["duplicates"]["matches"] == []


def test_doc_types_listed_by_side(client):
    types = client.get("/health").json()["doc_types"]
    assert "citizenship_front" in types and "citizenship_back" in types and "passport" in types
    assert client.get("/v1/checks", headers=ADMIN).status_code == 200
