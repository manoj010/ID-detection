"""Stage 3, steps 2-4: the same customer across documents and years."""

import numpy as np

from app.config import get_settings
from app.engines.face import DetectedFace
from app.rules import identity as r
from tests.conftest import CLIENT, upload_check

# ── pure rules ──────────────────────────────────────────────────────────


def test_bs_dates_and_devanagari_digits():
    assert r.norm_bs_date("२०५८-१०-०४") == "2058-10-04"
    assert r.norm_bs_date("2058/10/4") == "2058-10-04"
    assert r.norm_bs_date("10-04") == ""
    assert r.approx_ad_year_from_bs("2058-10-04") == 2002  # printed A.D. on the same card: 2002-01-17
    assert r.approx_ad_year_from_bs("2079-07-15") == 2022


def test_citizenship_number_from_either_document():
    assert r.citizenship_number({"document_number": "27-01-75-01234"}, "citizenship_front") == "27017501234"
    assert r.citizenship_number({"document_number": "969-338-7776", "citizenship_number": "२७-०१-७५-०१२३४"},
                                "national_id_front") == "27017501234"
    assert r.citizenship_number({"document_number": "969-338-7776"}, "national_id_front") == ""


def test_names_tolerate_order_and_spelling():
    assert r.name_similarity("Bhagawati Kumari Koirala Pokhrel", "Koirala Pokharel Bhagwati Kumari") >= 0.85
    assert r.name_similarity("Manoj Ale", "Ramesh Thapa") < 0.6
    assert r.name_similarity("Bishnu Prasad", "Vishnu Prasad") == 1.0


def test_transliteration():
    from app.rules.translit import to_latin
    assert to_latin("मनोज आँले") == "manoj aale"
    assert to_latin("श्याम कृष्ण श्रेष्ठ") == "shyaam krishna shreshtha"
    assert to_latin("सन्तोष") == "santosh"
    assert to_latin("२०५८") == "2058"


def test_names_across_scripts():
    for latin, nepali in [("Manoj Ale", "मनोज आँले"), ("Bhagawati Kumari", "भगवती कुमारी"),
                          ("Bishnu Prasad Pokhrel", "विष्णु प्रसाद पोखरेल"), ("Krishna Shrestha", "कृष्ण श्रेष्ठ")]:
        score, cross = r.name_compare(latin, nepali)
        assert cross and score >= 0.8, (latin, nepali, score)
    assert r.name_compare("Manoj Ale", "राम बहादुर थापा")[0] < 0.4


def test_english_name_against_nepali_only_document():
    out, issues = r.compare_fields({"full_name_np": "मनोज आले"}, "citizenship_front",
                                   {"full_name_en": "Manoj Ale"}, "national_id_front")
    assert out["full_name"]["status"] == "match" and out["full_name"]["cross_script"] is True
    assert issues == []
    _, issues = r.compare_fields({"full_name_np": "राम बहादुर थापा"}, None, {"full_name_en": "Manoj Ale"}, None)
    assert [i["code"] for i in issues] == ["name_mismatch"]


def test_age_at_photo_uses_bs_when_ad_missing():
    assert r.age_at_photo({"date_of_birth_ad": "2002-01-17", "issue_date_ad": "2022-11-01"}) == 20.8
    age = r.age_at_photo({"date_of_birth_bs": "२०५८-१०-०४", "issue_date_bs": "2074-05-10"})
    assert 15 <= age <= 17


def test_compare_fields():
    a = {"date_of_birth_ad": "2002-01-17", "full_name_en": "Manoj Ale", "father_name": "Hari Ale", "gender": "M"}
    same, issues = r.compare_fields(a, "national_id_front", dict(a, full_name_en="MANOJ  ALE"), "citizenship_back")
    assert issues == [] and same["full_name_en"]["status"] == "match"

    _, issues = r.compare_fields(a, None, dict(a, date_of_birth_ad="2003-01-17"), None)
    assert [i["code"] for i in issues] == ["dob_mismatch"] and issues[0]["severity"] == "fail"

    _, issues = r.compare_fields(a, None, dict(a, father_name="Hari Bahadur Ale"), None)
    assert [i["code"] for i in issues] == ["name_variant"]


def test_judge_face_thresholds():
    s = get_settings()
    assert r.judge_face(0.6, 2, False, s) == ("match", None)
    assert r.judge_face(0.28, 14, False, s)[0] == "match"            # aged threshold
    assert r.judge_face(0.28, 2, False, s)[1]["code"] == "face_weak_match"
    assert r.judge_face(0.2, 14, False, s)[1]["severity"] == "note"  # weak across the years
    assert r.judge_face(0.0, 2, False, s)[1]["severity"] == "fail"   # clearly different, recent
    assert r.judge_face(0.0, 14, False, s)[1]["severity"] == "warn"  # could be age
    assert r.judge_face(0.0, None, False, s)[1]["severity"] == "warn"
    assert r.judge_face(0.7, 2, True, s)[1]["code"] == "same_face_different_identity"


# ── through the API ─────────────────────────────────────────────────────

BASE = np.random.default_rng(42).standard_normal(512).astype(np.float32)
BASE /= np.linalg.norm(BASE)


def face_like(sim: float, seed: int) -> DetectedFace:
    """A face whose embedding has exactly `sim` cosine similarity with BASE."""
    v = np.random.default_rng(seed).standard_normal(512).astype(np.float32)
    v -= v.dot(BASE) * BASE
    v /= np.linalg.norm(v)
    e = sim * BASE + np.sqrt(1 - sim ** 2) * v
    return DetectedFace((10, 2, 50, 38), 0.9, (e / np.linalg.norm(e)).astype(np.float32))


PERSON = {"full_name_en": "Manoj Ale", "date_of_birth_ad": "2002-01-17", "father_name": "Hari Ale",
          "gender": "M"}
CITIZENSHIP = {**PERSON, "document_number": "27-01-75-01234", "issue_date_ad": "2018-03-01"}  # photo at 16
NID = {**PERSON, "document_number": "969-338-7776", "citizenship_number": "27-01-75-01234",
       "issue_date_ad": "2031-11-01"}  # photo at 29


def send(client, engines, fields, face, color, doc_type, ref="contact-1"):
    engines.docshield.result["fields"] = dict(fields)
    engines.face.faces = [face] if face is not None else []
    return upload_check(client, color=color, doc_type=doc_type, external_ref=ref).json()


def codes(body):
    return [i["code"] for i in body["rules"]["identity"]["issues"]]


def test_citizenship_then_nid_years_apart_with_weak_face_is_not_flagged(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front")
    nid = send(client, engines, NID, face_like(0.2, 2), (2, 2, 2), "national_id_front")
    ident = nid["rules"]["identity"]
    doc = ident["documents"][0]
    assert doc["fields"]["citizenship_number"]["status"] == "match"
    assert doc["fields"]["date_of_birth_ad"]["status"] == "match"
    assert doc["face"]["age_gap"] == 13.7 and doc["face"]["status"] == "weak"
    assert codes(nid) == ["face_weak_match_age_gap"]
    assert nid["verdict"] == "likely_real" and nid["flagged"] is False


def test_recent_documents_with_a_different_face_are_suspected_fake(client, engines):
    recent = {**NID, "issue_date_ad": "2030-01-01"}
    send(client, engines, recent, face_like(1.0, 1), (1, 1, 1), "national_id_front")
    lic = send(client, engines, {**PERSON, "issue_date_ad": "2031-01-01"}, face_like(0.0, 3), (3, 3, 3),
               "drivers_license_front")
    assert "face_mismatch" in lic["flag_reasons"]
    assert lic["verdict"] == "suspected_fake"


def test_birth_date_clash_is_suspected_fake(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front")
    nid = send(client, engines, {**NID, "date_of_birth_ad": "1999-05-05"}, face_like(0.9, 2), (2, 2, 2),
               "national_id_front")
    assert {"dob_mismatch", "same_face_different_identity"} <= set(nid["flag_reasons"])
    assert nid["verdict"] == "suspected_fake"


def test_best_match_in_the_gallery_decides(client, engines):
    send(client, engines, CITIZENSHIP, face_like(0.15, 1), (1, 1, 1), "citizenship_front")  # old, faded
    send(client, engines, NID, face_like(0.9, 2), (2, 2, 2), "national_id_front")            # recent
    lic = send(client, engines, {**PERSON, "issue_date_ad": "2032-01-01"}, face_like(1.0, 3), (3, 3, 3),
               "drivers_license_front")
    ident = lic["rules"]["identity"]
    assert len(ident["documents"]) == 2
    assert ident["best_face"]["similarity"] > 0.85
    assert not any(c.startswith("face_") for c in codes(lic))
    assert lic["flagged"] is False


def test_document_reviewed_as_fake_is_left_out(client, engines):
    bad = send(client, engines, {**PERSON, "date_of_birth_ad": "1990-01-01"}, face_like(-0.2, 9), (9, 9, 9),
               "national_id_front")
    client.post(f"/v1/checks/{bad['id']}/review", headers=CLIENT, json={"label": "fake", "doc_type": "national_id_front"})
    good = send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front")
    assert good["rules"]["identity"]["documents"] == []
    assert good["flagged"] is False


def test_citizenship_number_on_another_customer(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front", ref="contact-1")
    other = send(client, engines, {"full_name_en": "Someone Else", "document_number": "27-01-75-01234"},
                 face_like(-0.1, 5), (5, 5, 5), "citizenship_front", ref="contact-2")
    assert "citizenship_number_other_customer" in other["flag_reasons"]
    assert other["rules"]["identity"]["other_customers"]["citizenship_number"][0]["external_ref"] == "contact-1"


def test_same_face_on_another_customer(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front", ref="contact-1")
    other = send(client, engines, {"full_name_en": "Someone Else"}, face_like(0.8, 6), (6, 6, 6),
                 "national_id_front", ref="contact-2")
    assert "face_on_other_customer" in other["flag_reasons"]
    assert other["verdict"] == "inconclusive"


def test_no_reference_means_no_customer_comparison(client, engines):
    engines.docshield.result["fields"] = dict(CITIZENSHIP)
    body = upload_check(client, color=(1, 1, 1), doc_type="citizenship_front").json()
    assert body["rules"]["identity"]["documents"] == []
    assert body["rules"]["identity"]["citizenship_number"] == "27017501234"


def test_customer_view(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front")
    send(client, engines, NID, face_like(0.3, 2), (2, 2, 2), "national_id_front")
    send(client, engines, PERSON, None, (3, 3, 3), "national_id_back")

    listing = client.get("/v1/customers", headers=CLIENT).json()["items"]
    assert listing[0]["external_ref"] == "contact-1" and listing[0]["documents"] == 3

    view = client.get("/v1/customers/contact-1", headers=CLIENT).json()
    assert [d["doc_type"] for d in view["documents"]] == ["citizenship_front", "national_id_front", "national_id_back"]
    assert view["documents"][0]["age_at_photo"] == 16.1
    m = view["face_similarity"]
    assert m[0][0] == 1.0 and abs(m[0][1] - 0.3) < 0.01 and m[0][2] is None
    assert client.get("/v1/customers/nobody", headers=CLIENT).status_code == 404


# ── fixes from the first live run with DocShield ───────────────────────


def test_bs_dates_with_month_names_and_impossible_dates():
    assert r.norm_bs_date("२०७९ कार्तिक १५") == "2079-07-15"
    assert r.norm_bs_date("15 Kartik 2079") == "2079-07-15"
    assert r.norm_bs_date("२०३४-९०-२३") == ""   # month 90: misread
    assert r.norm_bs_date("1978-02-05") == ""   # an A.D. date in the B.S. field
    assert r.age_at_photo({"date_of_birth_ad": "2002-01-17", "issue_date_bs": "२०७९ कार्तिक १५"}) is not None


def test_gender_words():
    assert r.norm_gender("पुरुष") == "M" and r.norm_gender("Female") == "F"
    assert r.norm_gender("वंशज") == ""  # citizenship type, not a gender


def test_nid_back_cannot_carry_a_name(client, engines):
    """The NID back prints the address; a name read from it must not be compared."""
    send(client, engines, NID, face_like(1.0, 1), (1, 1, 1), "national_id_front")
    back = send(client, engines, {"full_name_en": "Shahid Lakhan", "father_name": "Rural Municipality - 1, Gorkha",
                                  "citizenship_number": "27-01-75-01234"}, None, (2, 2, 2), "national_id_back")
    doc = back["rules"]["identity"]["documents"][0]
    assert set(doc["fields"]) == {"citizenship_number"}
    assert doc["fields"]["citizenship_number"]["status"] == "match"
    assert back["flagged"] is False


def test_one_issue_per_field_across_earlier_documents(client, engines):
    send(client, engines, CITIZENSHIP, face_like(1.0, 1), (1, 1, 1), "citizenship_front")
    send(client, engines, NID, face_like(0.9, 2), (2, 2, 2), "national_id_front")
    third = send(client, engines, {**PERSON, "full_name_en": "Ramesh Thapa"}, face_like(0.9, 3), (3, 3, 3),
                 "drivers_license_front")
    assert codes(third).count("name_mismatch") == 1
    assert "Ramesh Thapa" in third["rules"]["identity"]["issues"][0]["detail"]


def test_docshield_prompt_knows_what_each_side_prints():
    from app.engines.docshield import _user_prompt
    back = _user_prompt(100, 100, "national_id_back")
    assert "CC NUMBER" in back and "does NOT print the holder's name" in back
    assert "ghost photo" in _user_prompt(100, 100, "national_id_front")


def test_captions_copied_as_values_are_ignored():
    got = r.usable({"father_name": "NATIONALITY", "issue_date_bs": "DATE OF ISSUE", "full_name_en": "Manoj Ale",
                    "mother_name": "Card Holder's Signature"}, "national_id_front")
    assert got == {"full_name_en": "Manoj Ale"}
