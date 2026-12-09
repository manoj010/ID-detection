"""Text reader (OCR): a second vision model that only transcribes the document.

It runs next to DocShield on an OpenAI-compatible server (LM Studio, e.g. a Qwen VL model) and returns the
same `fields`. The two are compared in app/services/ocr_compare.py. Empty OCR_BASE_URL / OCR_API_KEY use
DocShield's.
"""

from __future__ import annotations

import json
import re
import time

import httpx
from PIL import Image

from app.config import Settings
from app.engines.docshield import FIELD_KEYS, FIELDS_PROMPT, _guidance, normalize_fields, prepare_image

SYSTEM_PROMPT = (
    "You are an OCR engine for Nepali identity documents. Transcribe exactly what is printed on the document. "
    "Never correct, translate, convert or guess. Answer with JSON only."
)

SCHEMA = {
    "type": "object",
    "properties": {
        **{k: {"type": "string"} for k in FIELD_KEYS},
        "mrz_lines": {"type": "array", "items": {"type": "string"}},
        "other_numbers": {"type": "array", "items": {"type": "string"}},
    },
    "required": [*FIELD_KEYS, "mrz_lines", "other_numbers"],
}


class OcrError(RuntimeError):
    pass


def _prompt(w: int, h: int, doc_type: str | None) -> str:
    return (
        f"The document is expected to be a Nepali identity document; text may be Nepali (Devanagari) and English. "
        f"{_guidance(doc_type)}\n\nThe image is {w}x{h} pixels. Read the document and return JSON with " + FIELDS_PROMPT
        + " Copy digits exactly as printed, in whichever script they are printed. Do not judge whether the document is genuine."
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
        data_url, w, h = prepare_image(content, mime, img)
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
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "ocr_fields", "strict": True, "schema": SCHEMA}}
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
