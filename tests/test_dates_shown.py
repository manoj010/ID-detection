from app.engines.docshield import _user_prompt, drop_unprinted, drop_unprinted_claims, fields_prompt, fields_schema, normalize, normalize_fields
from app.rules.fields import date_pairs
from app.rules.nepali_digits import NEPALI_DIGITS_TO_ENGLISH, PROMPT_DIGIT_GUIDE, to_english_digits


def test_model_date_claims_are_dropped_and_visual_ones_kept():
    claim = "Corrected B.S. and A.D. dates: the conversion from B.S. to A.D. is mathematically accurate."
    visual = "The B.S. digits use a font that does not match the A.D. date."
    got = normalize({"verdict": "real", "real_indicators": [claim, "Photo blends in"], "fake_indicators": [visual],
                     "summary": "Genuine card. The B.S. and A.D. dates are consistent. Layout is right."})
    assert got["real_indicators"] == ["Photo blends in"]
    assert got["fake_indicators"] == [visual]
    assert got["summary"] == "Genuine card. Layout is right."


def test_date_pairs_converts_by_code():
    def one(bs):
        return date_pairs({"date_of_birth_bs": bs, "date_of_birth_ad": "2002-01-17"})[0]

    assert one("२०५८-१०-०४")["match"] is True
    assert one("2058-10-05")["match"] is False
    assert one("2058-10-05")["ad_as_bs"] == "2058-10-04"
    assert one("2055-90-08")["match"] is None
    assert date_pairs({"issue_date_ad": "2022-11-01"}) == []


def test_national_id_front_drops_issue_date_bs_and_schema_omits_it():
    fields = {"full_name_en": "Dorje Sherpa", "issue_date_ad": "2023-05-01", "issue_date_bs": "2015-03-22"}
    drop_unprinted(fields, "national_id_front")
    assert fields["issue_date_bs"] == "" and fields["issue_date_ad"] == "2023-05-01"
    assert "issue_date_bs" not in fields_schema("national_id_front")["properties"]


def test_national_id_has_no_parent_names():
    fields = {"full_name_en": "Ram Sharma", "father_name": "Sharma"}
    drop_unprinted(fields, "national_id_front")
    assert fields == {"full_name_en": "Ram Sharma", "father_name": ""}
    # even without a doc_type hint, a reading that identifies a National ID clears unprinted fields
    inferred = {"document_kind": "Nepal National Identity Card (राष्ट्रिय परिचयपत्र)", "mother_name": "992-431-7975"}
    drop_unprinted(inferred, None)
    assert inferred["mother_name"] == ""
    kept = {"father_name": "Hari Sharma"}
    drop_unprinted(kept, "citizenship_front")
    drop_unprinted(None, "national_id_front")
    assert kept == {"father_name": "Hari Sharma"}


def test_a_certificate_read_under_the_wrong_type_keeps_its_names():
    fields = {"document_kind": "Nepal citizenship certificate, front", "father_name": "Surya Thing"}
    drop_unprinted(fields, "national_id_front")
    assert fields["father_name"] == "Surya Thing"


def test_complaints_are_not_shown_as_reasons_it_looks_real():
    r = normalize({"verdict": "fake", "confidence": 95,
                   "fake_indicators": ["Discrepancy between B.S. and A.D. dates", "Text where names expected"],
                   "real_indicators": ["Incorrect data in name fields", "Lack of machine-readable lines",
                                       "No inconsistency in the fonts"]})
    assert r["fake_indicators"] == ["Text where names expected"]
    assert r["real_indicators"] == ["No inconsistency in the fonts"]


def test_leaked_json_keys_and_punctuation_are_dropped_from_indicators():
    r = normalize({
        "verdict": "fake",
        "confidence": 95,
        "fake_indicators": ["Incorrect field content"],
        "real_indicators": [
            ",",
            "fake_indicators': 1. A name line was replaced.",
            "document_kind: Nepal National Identity Card,",
            "father_name_en: '922-431-7975',",
            "mother_name_en: '992-431-7975'",
            "object)): an Nepal National Identity Card",
            "The chip is visible and appears in the correct location on the card.",
        ],
    })
    assert r["real_indicators"] == ["The chip is visible and appears in the correct location on the card."]


def test_national_id_prompt_and_schema_omit_unprinted_fields():
    nid_prompt = fields_prompt("national_id_front")
    for word in ("father_name", "mother_name", "grandfather_name", "birth_place", "foreign_passport_number", "mrz_lines"):
        assert word not in nid_prompt
    assert "parents' or ancestors'" not in nid_prompt

    nid_schema = fields_schema("national_id_front")
    for hidden in ("father_name", "mother_name", "grandfather_name", "birth_place", "foreign_passport_number", "mrz_lines"):
        assert hidden not in nid_schema["properties"]
        assert hidden not in nid_schema["required"]
    assert "full_name_en" in nid_schema["properties"]

    cit_prompt = fields_prompt("citizenship_front")
    assert "father_name" in cit_prompt and "mother_name" in cit_prompt
    assert "father_name" in fields_schema("citizenship_front")["required"]


def test_drop_unprinted_claims_strips_parent_regions_and_reasons_on_national_id():
    result = {
        "verdict": "fake",
        "summary": "The mother's name field is wrong. The photo edges look pasted.",
        "fake_indicators": [
            "The father's name field has been replaced with a number.",
            "The photo edges look pasted.",
        ],
        "real_indicators": ["The chip is visible."],
        "regions": [
            {"label": "Photo", "reason": "Edges look pasted.", "left": 10, "top": 10, "width": 20, "height": 20},
            {"label": "Mother's Name Field", "reason": "Date printed where mother's name expected.", "left": 20, "top": 60, "width": 20, "height": 5},
            {"label": "Father's Name Field", "reason": "Number printed where father's name expected.", "left": 20, "top": 50, "width": 20, "height": 5},
        ],
        "fields": {"document_kind": "Nepal National Identity Card", "father_name": "922-431-7975"},
    }
    drop_unprinted_claims(result, "national_id_front")
    assert result["fields"]["father_name"] == ""
    assert [r["label"] for r in result["regions"]] == ["Photo"]
    assert result["fake_indicators"] == ["The photo edges look pasted."]
    assert result["summary"] == "The photo edges look pasted."

    # citizenship certificates keep parent-field findings
    cit = {
        "fake_indicators": ["The father's name field is overwritten."],
        "regions": [{"label": "Father's Name Field", "reason": "Overwritten."}],
        "fields": {"document_kind": "Nepal citizenship certificate, front", "father_name": "Hari"},
    }
    drop_unprinted_claims(cit, "citizenship_front")
    assert cit["fields"]["father_name"] == "Hari" and len(cit["regions"]) == 1 and len(cit["fake_indicators"]) == 1


def test_nepali_unicode_digits_map_to_english_and_normalize_fields():
    assert len(NEPALI_DIGITS_TO_ENGLISH) == 10
    assert to_english_digits("२०३८-११-२२") == "2038-11-22"
    assert to_english_digits("९२२-४३१-७९७५") == "922-431-7975"
    assert to_english_digits("०१२३४५६७८९") == "0123456789"
    fields = normalize_fields({
        "date_of_birth_bs": "२०३८-११-२२",
        "document_number": "९२२-४३१-७९७५",
        "full_name_np": "दोर्जे शेर्पा",
        "other_numbers": ["२७-०१-७५-०१२३४"],
    })
    assert fields["date_of_birth_bs"] == "2038-11-22"
    assert fields["document_number"] == "922-431-7975"
    assert fields["full_name_np"] == "दोर्जे शेर्पा"
    assert fields["other_numbers"] == ["27-01-75-01234"]
    prompt = _user_prompt(100, 80, "national_id_front")
    assert PROMPT_DIGIT_GUIDE in prompt
    assert "month MM MUST be 01 to 12" in prompt
    assert "date_of_birth_ad" in prompt and "date_of_birth_bs" in prompt
