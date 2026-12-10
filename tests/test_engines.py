import json
import os
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.engines.docshield import DocShieldClient, DocShieldError, normalize_regions, parse_loose, prepare_image

REAL_MODELS = Path(os.environ.get("REAL_MODELS_DIR", Path(__file__).resolve().parent.parent / "models"))


def make_client(handler, **over):
    s = Settings(docshield_base_url="http://ds.test", docshield_api_key="k", **over)
    return DocShieldClient(s, transport=httpx.MockTransport(handler))


def test_docshield_structured_answer():
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        answer = {"verdict": "Fake", "confidence": 0.82, "summary": "edited", "real_indicators": [],
                  "fake_indicators": ["font mismatch"],
                  "suspicious_regions": [{"label": "Photo", "reason": "pasted", "x1": 10, "y1": 10, "x2": 50, "y2": 30}]}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    img = Image.new("RGB", (100, 50))
    out = make_client(handler).analyze(b"bytes", "image/png", img)
    assert seen["auth"] == "Bearer k"
    assert seen["body"]["response_format"]["type"] == "json_schema"
    assert seen["body"]["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert out["verdict"] == "fake" and out["confidence"] == 82.0
    assert out["regions"] == [{"label": "Photo", "reason": "pasted", "left": 10.0, "top": 20.0, "width": 40.0, "height": 40.0}]


def test_docshield_national_id_omits_parent_fields_from_schema_and_strips_claims():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        answer = {
            "verdict": "fake",
            "confidence": 95,
            "summary": "The mother's name field is wrong.",
            "real_indicators": [",", "father_name_en: '922-431-7975'", "Chip is visible."],
            "fake_indicators": ["The father's name field is a number."],
            "suspicious_regions": [
                {"label": "Mother's Name Field", "reason": "Date where mother's name expected.", "x1": 10, "y1": 10, "x2": 50, "y2": 30},
            ],
            "fields": {"document_kind": "Nepal National Identity Card", "full_name_en": "Dorje Sherpa"},
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    out = make_client(handler).analyze(b"bytes", "image/png", Image.new("RGB", (100, 50)), doc_type="national_id_front")
    props = seen["body"]["response_format"]["json_schema"]["schema"]["properties"]["fields"]["properties"]
    assert "father_name" not in props and "mother_name" not in props
    assert out["regions"] == [] and out["fake_indicators"] == [] and out["real_indicators"] == ["Chip is visible."]


def test_docshield_free_text_answer():
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": "Looks manipulated, 70% sure"}}]})
    out = make_client(handler).analyze(b"x", "image/png", Image.new("RGB", (10, 10)))
    assert out["verdict"] == "fake" and out["confidence"] == 70.0 and out["loose"] is True


def test_docshield_errors():
    with pytest.raises(DocShieldError, match="500"):
        make_client(lambda r: httpx.Response(500, text="boom")).analyze(b"x", "image/png", Image.new("RGB", (5, 5)))
    with pytest.raises(DocShieldError, match="not set up"):
        DocShieldClient(Settings(docshield_base_url="")).analyze(b"x", "image/png", Image.new("RGB", (5, 5)))


def test_prepare_image_scales_large_images():
    big = Image.new("RGB", (2560, 1280))
    url, w, h = prepare_image(b"orig", "image/jpeg", big)
    assert (w, h) == (1280, 640) and url.startswith("data:image/png")
    url, w, h = prepare_image(b"orig", "image/jpeg", Image.new("RGB", (300, 200)))
    assert (w, h) == (300, 200) and url == "data:image/jpeg;base64,b3JpZw=="


def test_regions_accept_fractions_and_drop_tiny_boxes():
    regs = normalize_regions([{"x1": 0.1, "y1": 0.1, "x2": 0.5, "y2": 0.5}, {"x1": 0.2, "y1": 0.2, "x2": 0.2, "y2": 0.9}], 100, 100)
    assert len(regs) == 1 and regs[0]["left"] == 10.0 and regs[0]["width"] == 40.0
    assert parse_loose('noise {"verdict":"real","confidence":55} tail')["confidence"] == 55.0


@pytest.mark.skipif(not (REAL_MODELS / "vit_id_card_binary_20k.pth").exists(), reason="built-in DocuGuard models not present")
def test_real_docuguard_models_run():
    from app.engines.docuguard.pipeline import DocuGuardEngine
    engine = DocuGuardEngine(REAL_MODELS)
    img = Image.new("RGB", (640, 400), (230, 220, 200))
    out = engine.run(img, "citizenship", lambda stage, slug: None)
    assert out["judged_as"] == "citizenship" and out["fallback"] is True
    assert out["binary"]["model"] == "builtin:vit:id_card"
    assert out["doc_type"]["predicted"] in ("ID Card", "Passport", "Driver License")
    assert out["verdict"] in ("real", "fake")


def test_missing_models_message_says_what_is_there(tmp_path):
    from app.engines.docuguard.pipeline import DocuGuardEngine, DocuGuardUnavailable
    (tmp_path / "final_models").mkdir()
    engine = DocuGuardEngine(tmp_path)
    with pytest.raises(DocuGuardUnavailable, match="it contains: final_models/"):
        engine.run(Image.new("RGB", (64, 64)), "passport", lambda stage, slug: None)
    assert "does not exist" in DocuGuardEngine(tmp_path / "nope").missing_models_message()


def test_docshield_401_explains_the_key():
    with pytest.raises(DocShieldError, match="API key in Settings"):
        make_client(lambda r: httpx.Response(401, json={"error": "token required"})).analyze(
            b"x", "image/png", Image.new("RGB", (5, 5)))


def test_health_probe_catches_a_model_that_lists_but_does_not_answer():
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "docshield-7b"}]})
        return httpx.Response(404, json={"detail": "Not Found"})

    c = make_client(handler)
    assert c.ping() is True                       # the old check said "online"
    h = c.health()
    assert h["working"] is False and "404" in h["probe"]["error"]
    c.health()                                    # cached: no second request
    assert calls.count("/v1/chat/completions") == 1

    try:
        c.analyze(b"x", "image/png", Image.new("RGB", (8, 8)))
    except Exception:
        pass
    assert "404" in c.health()["last_error"] and c.health()["last_error_at"]


def test_health_probe_ok():
    c = make_client(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]}))
    assert c.health()["working"] is True
