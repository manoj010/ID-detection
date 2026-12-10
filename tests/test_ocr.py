"""The text reader (second reader): reading, comparing and merging."""

import httpx

from app.config import Settings
from app.engines.ocr import OcrClient, OcrError, parse_fields, prepare_ocr_image
from app.services.ocr_compare import compare, norm
from tests.conftest import CLIENT, png, upload_check


def enable(client, **extra):
    values = {"ocr_enabled": True, "ocr_model": "qwen-vl", **extra}
    assert client.put("/v1/settings", headers=CLIENT, json={"values": values}).status_code == 200


# ── comparison ───────────────────────────────────────────────────────────────

def test_digits_scripts_spacing_and_order_are_not_differences():
    assert norm("date_of_birth_bs", "२०५८-१०-०४") == norm("date_of_birth_bs", "2058/10/04")
    assert norm("citizenship_number", "27-01-75 01234") == norm("citizenship_number", "27017501234")
    assert norm("full_name_en", "ALE  Manoj") == norm("full_name_en", "Manoj Ale")
    assert norm("gender", "पुरुष") == norm("gender", "Male") == "M"
    assert norm("date_of_birth_ad", "२००२-०१-१७") == "2002-01-17"


def test_disagreement_picks_the_valid_date_and_warns():
    r = compare({"date_of_birth_bs": "२०५६-९०-०४", "date_of_birth_ad": "2002-01-17"},
                {"date_of_birth_bs": "२०५८-१०-०४", "date_of_birth_ad": "2002-01-17"}, prefer="docshield")
    assert r["merged"]["date_of_birth_bs"] == "२०५८-१०-०४"      # the other one is not a real date
    assert [i["code"] for i in r["issues"]] == ["ocr_mismatch"] and r["issues"][0]["severity"] == "warn"
    # two real dates: the one that equals the A.D. date wins whatever the preference
    r = compare({"date_of_birth_bs": "2058-10-05", "date_of_birth_ad": "2002-01-17"},
                {"date_of_birth_bs": "2058-10-04", "date_of_birth_ad": "2002-01-17"}, prefer="docshield")
    assert r["merged"]["date_of_birth_bs"] == "2058-10-04"


def test_one_reader_empty_uses_the_other_and_names_only_note():
    r = compare({"full_name_en": "Manoj Ale", "document_number": ""}, {"full_name_en": "Manoj Alee", "document_number": "969-338-7776"})
    assert r["merged"]["document_number"] == "969-338-7776"
    assert [i["code"] for i in r["issues"]] == ["ocr_name_differs"] and r["issues"][0]["severity"] == "note"


def test_prefer_decides_when_both_are_plausible():
    a, b = {"citizenship_number": "27-01-75-01234"}, {"citizenship_number": "27-01-75-01235"}
    assert compare(a, b, prefer="ocr")["merged"]["citizenship_number"] == "27-01-75-01235"
    assert compare(a, b, prefer="docshield")["merged"]["citizenship_number"] == "27-01-75-01234"


# ── the engine ───────────────────────────────────────────────────────────────

def reader(handler, **cfg):
    s = Settings(ocr_enabled=True, ocr_model="qwen-vl", docshield_base_url="http://lm.test", **cfg)
    return OcrClient(s, transport=httpx.MockTransport(handler))


def test_reads_fields_and_falls_back_to_the_docshield_server_and_key():
    seen = {}

    def handler(req):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers.get("authorization"), req.read().decode()
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"full_name_en": "Manoj Ale", "other_numbers": ["1"]}'}}]})

    from PIL import Image
    import io
    img = Image.open(io.BytesIO(png()))
    client = reader(handler, docshield_api_key="tok")
    out = client.read(png(), "image/png", img, "national_id_front")
    assert out["fields"]["full_name_en"] == "Manoj Ale" and out["fields"]["other_numbers"] == ["1"]
    assert seen["url"] == "http://lm.test/v1/chat/completions" and seen["auth"] == "Bearer tok"
    assert '"qwen-vl"' in seen["body"] and "OCR engine" in seen["body"]


def test_prepare_ocr_image_upscales_small_and_caps_large():
    from PIL import Image
    _, w1, h1 = prepare_ocr_image(Image.new("RGB", (400, 250)))
    assert (w1, h1) == (800, 500)
    _, w2, h2 = prepare_ocr_image(Image.new("RGB", (3000, 2000)))
    assert (w2, h2) == (2048, 1365)


def test_reader_errors_are_clear():
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(png()))
    bad = reader(lambda req: httpx.Response(500, text="boom"))
    try:
        bad.read(png(), "image/png", img)
        assert False
    except OcrError as exc:
        assert "500" in str(exc)
    off = OcrClient(Settings(ocr_enabled=True, ocr_model=""))
    try:
        off.read(png(), "image/png", img)
        assert False
    except OcrError as exc:
        assert "not set up" in str(exc)


def test_parse_fields_accepts_nested_and_free_text():
    assert parse_fields('{"fields": {"gender": "M"}}')["gender"] == "M"
    assert parse_fields('Here you go: {"gender": "F"} done')["gender"] == "F"
    assert parse_fields("no json")["gender"] == ""


# ── in a check ───────────────────────────────────────────────────────────────

def test_off_by_default(client, engines):
    upload_check(client)
    assert engines.ocr.calls == 0
    assert "ocr" not in (upload_check(client, color=(1, 1, 1)).json()["timings"] or {})


def test_agreeing_readers_change_nothing(client, engines):
    enable(client)
    body = upload_check(client).json()
    assert engines.ocr.calls == 1 and body["verdict"] == "likely_real"
    assert body["rules"]["ocr"]["status"] == "compared" and body["rules"]["ocr"]["issues"] == []
    assert "ocr" in body["timings"]


def test_disagreement_goes_to_review_and_the_merged_fields_feed_the_rules(client, engines):
    enable(client)
    # DocShield misread the B.S. birth date; the text reader got it right and the A.D. date agrees
    engines.docshield.result["fields"] = {"full_name_en": "Ram Sharma", "date_of_birth_bs": "२०५६-९०-०४", "date_of_birth_ad": "2002-01-17", "issue_date_ad": "2022-11-01"}
    engines.ocr.fields = {"full_name_en": "Ram Sharma", "date_of_birth_bs": "२०५८-१०-०४", "date_of_birth_ad": "2002-01-17", "issue_date_ad": "2022-11-01"}
    body = upload_check(client, doc_type="national_id_front").json()
    assert body["verdict"] == "inconclusive" and "ocr_mismatch" in body["flag_reasons"]
    # merged fields passed the date rules (the valid date was used), so only the disagreement flags it
    assert "dob_bs_ad_match" not in body["flag_reasons"]


def test_reader_down_is_flagged_not_fatal(client, engines):
    enable(client)
    engines.ocr.error = "server down"
    body = upload_check(client).json()
    assert body["verdict"] == "inconclusive" and "ocr_unavailable" in body["flag_reasons"]
    assert body["docshield"]["verdict"] == "real"


def test_text_reader_alone_can_supply_fields_when_docshield_fails(client, engines):
    enable(client)
    engines.docshield.error = "down"
    engines.ocr.fields = {"full_name_en": "Ram Sharma", "date_of_birth_ad": "2010-05-01", "issue_date_ad": "2022-11-01"}
    body = upload_check(client, doc_type="national_id_front").json()
    assert "min_age_at_issue" in body["flag_reasons"] and "docshield_unavailable" in body["flag_reasons"]


def test_settings_for_the_reader(client):
    got = {i["key"]: i for i in client.get("/v1/settings", headers=CLIENT).json()["items"]}
    assert got["ocr_enabled"]["value"] is False and got["ocr_prefer"]["options"] == ["ocr", "docshield"]
    assert client.put("/v1/settings", headers=CLIENT, json={"values": {"ocr_prefer": "nope"}}).status_code == 422
    assert client.post("/v1/settings/test-ocr", headers=CLIENT).json()["ok"] is True


def test_family_names_are_kept_only_when_both_readers_agree():
    ds = {"father_name": "Vijay Prasad", "mother_name": "Gauri Prasad", "grandfather_name": "Pratin Bhattrai", "full_name_en": "Prabin"}
    ocr = {"father_name": "", "mother_name": "", "grandfather_name": "Bishnu Prasad Bhattrai", "full_name_en": "Prabin"}
    out = compare(ds, ocr)
    assert out["merged"]["father_name"] == "" and out["merged"]["mother_name"] == "" and out["merged"]["grandfather_name"] == ""
    assert out["merged"]["full_name_en"] == "Prabin"
    assert {r["field"]: r["status"] for r in out["rows"]}["father_name"] == "unconfirmed"
    assert [i["code"] for i in out["issues"]] == ["names_unconfirmed"]
    agreed = compare({"father_name": "Ram Sharma"}, {"father_name": "Sharma Ram"})
    assert agreed["merged"]["father_name"] == "Ram Sharma" and agreed["issues"] == []


def test_a_placeholder_name_is_read_as_empty():
    from app.engines.docshield import normalize_fields
    out = normalize_fields({"father_name": "01-0000000000 (0000000000)", "mother_name": "---", "full_name_en": "Ram"})
    assert out["father_name"] == "" and out["mother_name"] == "" and out["full_name_en"] == "Ram"
