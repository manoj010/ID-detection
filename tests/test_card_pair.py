"""QR on the National ID back, and linking the two sides of one card."""

import io

import numpy as np
from PIL import Image

from tests.conftest import CLIENT, upload_check


def qr_png(text: str) -> bytes:
    import zxingcpp
    code = np.asarray(zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=4))
    card = Image.new("L", (code.shape[1] + 200, code.shape[0] + 80), 255)
    card.paste(Image.fromarray(code), (40, 40))
    buf = io.BytesIO()
    card.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def send_back(client, engines, fields, qr_text=None, ref="contact-1", color=(4, 4, 4)):
    engines.docshield.result["fields"] = dict(fields)
    engines.face.faces = []
    if qr_text is None:
        return upload_check(client, color=color, doc_type="national_id_back", external_ref=ref).json()
    return client.post("/v1/checks", headers=CLIENT, files={"image": ("back.png", qr_png(qr_text), "image/png")},
                       data={"doc_type": "national_id_back", "external_ref": ref}).json()


def send_front(client, engines, fields, doc_type="national_id_front", ref="contact-1", color=(3, 3, 3)):
    engines.docshield.result["fields"] = dict(fields)
    return upload_check(client, color=color, doc_type=doc_type, external_ref=ref).json()


def test_qr_on_nid_back_is_read_and_numbers_checked(client, engines):
    body = send_back(client, engines, {"citizenship_number": "27-01-76-01178"}, "CC:27017601178;NIN:9693387776")
    qr = body["rules"]["qr"]
    assert qr["status"] == "decoded" and "9693387776" in qr["text"]
    assert qr["numbers_in_qr"] == {"citizenship_number": True}
    assert body["flagged"] is False


def test_printed_number_missing_from_qr_is_a_note(client, engines):
    body = send_back(client, engines, {"citizenship_number": "11-11-11-11111"}, "CC:27017601178")
    assert body["rules"]["qr"]["numbers_in_qr"] == {"citizenship_number": False}
    assert "qr_number_not_found" in body["notes"] and body["flagged"] is False


def test_unreadable_qr_is_a_note(client, engines):
    body = send_back(client, engines, {})
    assert body["rules"]["qr"]["status"] == "not_read"
    assert "qr_not_read" in body["notes"]


def test_no_qr_section_on_documents_without_one(client, engines):
    body = send_front(client, engines, {})
    assert body["rules"]["qr"] is None


def test_citizenship_front_and_back_link_by_number(client, engines):
    send_front(client, engines, {"document_number": "27-01-76-01178"}, doc_type="citizenship_front")
    back = send_front(client, engines, {"document_number": "27-01-76-01178"}, doc_type="citizenship_back",
                      color=(5, 5, 5))
    pair = back["rules"]["identity"]["card_pair"]
    assert pair["side"] == "citizenship_front" and pair["status"] == "linked"
    assert pair["citizenship_number"]["status"] == "match"


def test_two_different_cards_are_flagged(client, engines):
    send_front(client, engines, {"document_number": "27-01-76-01178"}, doc_type="citizenship_front")
    back = send_front(client, engines, {"document_number": "99-99-99-99999"}, doc_type="citizenship_back",
                      color=(5, 5, 5))
    assert back["rules"]["identity"]["card_pair"]["status"] == "numbers_differ"
    assert "citizenship_number_mismatch" in back["flag_reasons"]


def test_nid_front_linked_through_the_back_qr(client, engines):
    send_back(client, engines, {"citizenship_number": "27-01-76-01178"}, "CC:27017601178;NIN:9693387776")
    front = send_front(client, engines, {"document_number": "969-338-7776", "full_name_en": "Manoj Ale"})
    pair = front["rules"]["identity"]["card_pair"]
    assert pair["nin_in_qr"] is True and pair["status"] == "linked"
    assert front["flagged"] is False


def test_nid_front_not_in_back_qr_is_flagged(client, engines):
    send_back(client, engines, {}, "CC:27017601178;NIN:1112223334")
    front = send_front(client, engines, {"document_number": "969-338-7776"})
    assert front["rules"]["identity"]["card_pair"]["nin_in_qr"] is False
    assert "card_sides_mismatch" in front["flag_reasons"]


def test_nid_sides_without_a_shared_number(client, engines):
    send_back(client, engines, {"citizenship_number": "27-01-76-01178"})
    front = send_front(client, engines, {"document_number": "969-338-7776"})
    assert front["rules"]["identity"]["card_pair"]["status"] == "no_shared_number"
    assert front["flagged"] is False
