from app.engines.docshield import drop_unprinted, normalize
from app.rules.fields import date_pairs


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
    assert one("2055-90-08")["match"] is None
    assert date_pairs({"issue_date_ad": "2022-11-01"}) == []


def test_national_id_has_no_parent_names():
    fields = {"full_name_en": "Ram Sharma", "father_name": "Sharma"}
    drop_unprinted(fields, "national_id_front")
    assert fields == {"full_name_en": "Ram Sharma", "father_name": ""}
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
