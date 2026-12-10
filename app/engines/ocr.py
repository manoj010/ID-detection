"""Text reader (OCR): a second vision model that only transcribes the document.

It runs next to DocShield on an OpenAI-compatible server (LM Studio, e.g. a Qwen VL model) and returns the
same `fields`. The two are compared in app/services/ocr_compare.py. Empty OCR_BASE_URL / OCR_API_KEY use
DocShield's.
"""

from __future__ import annotations

import base64
import io
import json
import re
import time

import httpx
from PIL import Image, ImageEnhance

from app.config import Settings
from app.engines.docshield import _guidance, fields_prompt, fields_schema, normalize_fields
from app.rules.nepali_digits import PROMPT_DIGIT_GUIDE

SYSTEM_PROMPT = (
    "You are an OCR engine for Nepali identity documents. Transcribe exactly what is printed on the document. "
    "Never correct, translate, convert or guess. Answer with JSON only."
)

SCHEMA = fields_schema()


class OcrError(RuntimeError):
    pass


OCR_MIN_SIDE = 1600
OCR_MAX_SIDE = 2048


def prepare_ocr_image(img: Image.Image) -> tuple[str, int, int]:
    """Upscale small images and sharpen contrast for text reading without altering docshield's forensic image."""
    w, h = img.size
    longest = max(w, h) or 1
    if longest < OCR_MIN_SIDE:
        scale = min(2.0, OCR_MIN_SIDE / longest)
    elif longest > OCR_MAX_SIDE:
        scale = OCR_MAX_SIDE / longest
    else:
        scale = 1.0
    work = img.convert("RGB")
    if scale != 1.0:
        cw, ch = max(1, round(w * scale)), max(1, round(h * scale))
        work = work.resize((cw, ch), Image.LANCZOS)
    else:
        cw, ch = w, h
    work = ImageEnhance.Contrast(work).enhance(1.25)
    work = ImageEnhance.Sharpness(work).enhance(1.4)
    buf = io.BytesIO()
    work.save(buf, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}", cw, ch


def _prompt(w: int, h: int, doc_type: str | None) -> str:
    return (
        f"The document is expected to be a Nepali identity document; text may be Nepali (Devanagari) and English. "
        f"{PROMPT_DIGIT_GUIDE} {_guidance(doc_type)}\n\nThe image is {w}x{h} pixels. Read the document and return JSON with "
        + fields_prompt(doc_type)
        + " Copy digits accurately as printed (Devanagari Unicode ०१२३४५६७८९ or English 0-9). Do not judge whether the document is genuine."
    )


def parse_fields(raw: str) -> dict:
    """The fields from the model's answer: JSON (flat, or under "fields"), or the first {...} in free text."""
    try:
        obj = json.loads(raw)
    except ValueError:
        m = re.search(r"\{[\s\S]*\}", raw)
        try:
            obj = json.loads(m.group(0)) if m else {}
        except ValueError:
            obj = {}
    if isinstance(obj, dict) and isinstance(obj.get("fields"), dict):
        obj = obj["fields"]
    return normalize_fields(obj)


class OcrClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.transport = transport

    @property
    def base_url(self) -> str:
        return (self.s.ocr_base_url or self.s.docshield_base_url).strip().rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.s.ocr_enabled and self.s.ocr_model.strip() and self.base_url)

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "ngrok-skip-browser-warning": "1"}
        key = (self.s.ocr_api_key or self.s.docshield_api_key).strip()
        if key:
            scheme = f"{self.s.docshield_auth_scheme} " if self.s.docshield_auth_scheme else ""
            h[self.s.docshield_auth_header or "Authorization"] = scheme + key
        return h

    def _client(self, timeout: float) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, headers=self._headers(), timeout=timeout, transport=self.transport)

    def probe(self) -> dict:
        """A tiny real request, for the Settings page's test button."""
        if not (self.s.ocr_model.strip() and self.base_url):
            return {"ok": False, "error": "Set the reader's model name (and a server URL) first.", "latency_ms": None}
        started = time.monotonic()
        body = {"model": self.s.ocr_model, "max_tokens": 2, "temperature": 0,
                "messages": [{"role": "user", "content": "Reply with OK."}]}
        try:
            with self._client(30) as c:
                res = c.post("/v1/chat/completions", json=body)
            ok = res.status_code == 200 and bool(res.json().get("choices"))
            error = None if ok else f"HTTP {res.status_code}: {res.text[:200]}"
        except (httpx.HTTPError, ValueError) as exc:
            ok, error = False, str(exc)[:200]
        return {"ok": ok, "error": error, "latency_ms": int((time.monotonic() - started) * 1000)}

    def read(self, content: bytes, mime: str, img: Image.Image, doc_type: str | None = None) -> dict:
        if not self.configured:
            raise OcrError("The text reader is not set up (turn it on and give it a model name in Settings).")
        data_url, w, h = prepare_ocr_image(img)
        body = {
            "model": self.s.ocr_model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": _prompt(w, h, doc_type)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
        }
        if self.s.ocr_structured:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "ocr_fields", "strict": True, "schema": fields_schema(doc_type)}}
        try:
            with self._client(self.s.ocr_timeout) as c:
                res = c.post("/v1/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise OcrError(f"Could not reach the text reader server: {exc}") from exc
        if res.status_code >= 400:
            raise OcrError(f"The text reader server returned {res.status_code}: {res.text[:300]}")
        try:
            raw = res.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise OcrError(f"The text reader returned an unexpected response: {res.text[:200]}") from exc
        if not raw.strip():
            raise OcrError("The text reader returned an empty answer.")
        return {"fields": parse_fields(raw), "model": self.s.ocr_model, "seen_size": [w, h]}
