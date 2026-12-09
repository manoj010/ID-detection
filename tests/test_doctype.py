"""'Detect automatically': DocShield names the type first, and the text on the card cross-checks it."""

from app.services import doctype
from tests.conftest import CLIENT, upload_check


def sure(kind, conf=92, evidence="the title says so"):
    return {"doc_type": kind, "confidence": conf, "evidence": evidence}


def check(client, **form):
    res = upload_check(client, **form)
    assert res.status_code in (200, 201), res.text
    return res.json()


def test_detected_type_is_used_for_the_whole_check(client, engines):
    engines.docshield.classification = sure("national_id_front")
    body = check(client)
    assert body["doc_type_hint"] is None and body["doc_type"] == "national_id_front"
    assert body["rules"]["doc_type"]["source"] == "detected" and body["rules"]["doc_type"]["confidence"] == 92
    assert engines.docshield.doc_type == "national_id_front"          # DocShield's main pass got the type
    assert engines.docuguard.calls[-1][0] == "national_id_front"      # and so did the forgery models
    assert "doc_type_uncertain" not in body["flag_reasons"]


def test_a_given_type_is_not_asked_again(client, engines):
    engines.docshield.classification = sure("passport")
    body = check(client, doc_type="citizenship_front")
    assert engines.docshield.classify_calls == 0
    assert body["doc_type"] == "citizenship_front" and body["rules"]["doc_type"]["source"] == "given"


def test_an_unsure_answer_is_not_used_and_is_flagged(client, engines):
    engines.docshield.classification = sure("citizenship_back", conf=40)
    body = check(client)
    assert body["doc_type"] is None and engines.docshield.doc_type is None
    assert "doc_type_uncertain" in body["flag_reasons"] and body["flagged"]
    assert body["rules"]["doc_type"]["guess"] == "citizenship_back"


def test_other_is_left_alone_without_an_alarm(client, engines):
    engines.docshield.classification = sure("other", conf=90)
    body = check(client)
    assert body["doc_type"] is None and "doc_type_uncertain" not in body["flag_reasons"]


def test_a_selfie_is_checked_as_a_photo(client, engines):
    engines.docshield.classification = sure("selfie")
    body = check(client)
    assert body["doc_type"] == "selfie" and "photo_only" in body["notes"] and body["rules"]["photo_only"]


def test_failure_to_detect_does_not_fail_the_check(client, engines):
    engines.docshield.classification = RuntimeError("tunnel down")
    body = check(client)
    assert body["status"] == "done" and body["doc_type"] is None
    assert body["rules"]["doc_type"]["source"] == "unknown" and "doc_type_uncertain" not in body["flag_reasons"]


def test_text_that_contradicts_the_detected_type_is_flagged(client, engines):
    engines.docshield.classification = sure("citizenship_front")
    engines.docshield.result["fields"] = {"full_name_en": "Ram Sharma", "document_kind": "Nepal passport, data page"}
    body = check(client)
    assert "doc_type_uncertain" in body["flag_reasons"]
    assert "passport" in body["rules"]["doc_type"]["issues"][0]["detail"]


def test_text_that_contradicts_the_given_type_is_flagged(client, engines):
    engines.docshield.result["fields"] = {"document_kind": "Nepal National ID card, back"}
    body = check(client, doc_type="national_id_front")
    assert "doc_type_mismatch" in body["flag_reasons"]


def test_matching_text_is_quiet(client, engines):
    engines.docshield.classification = sure("national_id_back")
    engines.docshield.result["fields"] = {"document_kind": "Nepal National ID card, back"}
    assert check(client)["rules"]["doc_type"]["issues"] == []


def test_the_mrz_lines_say_passport():
    fields = {"mrz_lines": ["P<NPLSHARMA<<RAM<<<<<<<<<<<<<<<<<<<<<<<<<<<", "1234567890NPL8001012M3001019<<<<<<<<<<<<<<04"]}
    assert doctype.crosscheck("citizenship_front", "given", fields)[0]["code"] == "doc_type_mismatch"
    assert doctype.crosscheck("passport", "given", fields) == []
