"""DocShield: the docshield-7b vision LLM on an OpenAI-compatible server (LM Studio).

Server-side port of docshield-checker/src/api.js: same prompt, JSON schema,
normalisation and loose fallback parsing.
"""

from __future__ import annotations

import base64
import io
import json
import re

import httpx
from PIL import Image

from app.config import Settings

SYSTEM_PROMPT = (
    "You are DocShield, an image forensics expert. Analyze the image for authenticity: "
    "AI generation, photo editing, splicing, manipulation or document forgery. Respond in English only."
)


def _user_prompt(w: int, h: int) -> str:
    return (
        f"The image is {w}x{h} pixels. Analyze this image. Return JSON with: verdict (\"real\" or \"fake\"), "
        "confidence (a number from 0 to 100, e.g. 85, for how confident you are in the verdict), summary (2-3 sentences), "
        "real_indicators (list of reasons it looks real), fake_indicators (list of reasons it looks fake), "
        "suspicious_regions (the specific areas that look fake or manipulated; each with label, reason, and bounding box "
        "x1, y1, x2, y2 in PIXEL coordinates of the image). Use an empty list if no area looks fake."
    )


SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["real", "fake"]},
        "confidence": {"type": "number"},
        "summary": {"type": "string"},
        "real_indicators": {"type": "array", "items": {"type": "string"}},
        "fake_indicators": {"type": "array", "items": {"type": "string"}},
        "suspicious_regions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "reason": {"type": "string"},
                    "x1": {"type": "number"},
                    "y1": {"type": "number"},
                    "x2": {"type": "number"},
                    "y2": {"type": "number"},
                },
                "required": ["label", "reason", "x1", "y1", "x2", "y2"],
            },
        },
    },
    "required": ["verdict", "confidence", "summary", "real_indicators", "fake_indicators", "suspicious_regions"],
}

MAX_SIDE = 1280


class DocShieldError(RuntimeError):
    pass


def prepare_image(content: bytes, mime: str, img: Image.Image) -> tuple[str, int, int]:
    """Data URL plus the size the model sees. Large images are scaled down (lossless PNG)
    so the pixel boxes the model returns refer to the image it actually saw."""
    w, h = img.size
    scale = min(1.0, MAX_SIDE / max(w, h))
    if scale == 1.0:
        return f"data:{mime};base64,{base64.b64encode(content).decode()}", w, h
    cw, ch = round(w * scale), round(h * scale)
    buf = io.BytesIO()
    img.resize((cw, ch), Image.LANCZOS).save(buf, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}", cw, ch


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def normalize_regions(items, w: int, h: int) -> list[dict]:
    """Pixel boxes -> percentages of the image (0-100), clamped. Accepts 0-1 fractions too."""
    if not isinstance(items, list) or not w or not h:
        return []
    boxes = [(r, [_num(r.get(k)) for k in ("x1", "y1", "x2", "y2")]) for r in items if isinstance(r, dict)]
    fractional = bool(boxes) and all(v is not None and 0 <= v <= 1 for _, b in boxes for v in b)
    sx, sy = (100, 100) if fractional else (100 / w, 100 / h)
    clamp = lambda v: max(0.0, min(100.0, v))  # noqa: E731
    out = []
    for r, (x1, y1, x2, y2) in boxes:
        if None in (x1, y1, x2, y2):
            continue
        left, right = clamp(min(x1, x2) * sx), clamp(max(x1, x2) * sx)
        top, bottom = clamp(min(y1, y2) * sy), clamp(max(y1, y2) * sy)
        if right - left < 0.5 or bottom - top < 0.5:
            continue
        out.append({
            "label": r.get("label") or "Suspicious area",
            "reason": r.get("reason") or "",
            "left": round(left, 2), "top": round(top, 2),
            "width": round(right - left, 2), "height": round(bottom - top, 2),
        })
    return out


def normalize(obj: dict) -> dict:
    c = _num(obj.get("confidence"))
    if c is not None and 0 < c <= 1:
        c *= 100
    lst = lambda k: obj.get(k) if isinstance(obj.get(k), list) else []  # noqa: E731
    return {
        "verdict": "fake" if "fake" in str(obj.get("verdict", "")).lower() else "real",
        "confidence": None if c is None else round(max(0.0, min(100.0, c)), 1),
        "summary": str(obj.get("summary") or ""),
        "real_indicators": [str(x) for x in lst("real_indicators")],
        "fake_indicators": [str(x) for x in lst("fake_indicators")],
        "suspicious_regions": lst("suspicious_regions"),
    }


def parse_loose(text: str) -> dict:
    """Pull a result out of free-form text when structured output is off or ignored."""
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            return normalize(json.loads(m.group(0)))
        except (ValueError, AttributeError):
            pass
    pct = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", text)
    dec = re.search(r"confidence[^0-9]{0,20}(0?\.\d+)", text, re.I)
    conf = float(pct.group(1)) if pct else float(dec.group(1)) * 100 if dec else None
    fake = re.search(r"(ai[- ]generated|fake|manipulated|forged|synthetic|edited)", text, re.I)
    return {
        "verdict": "fake" if fake else "real", "confidence": conf, "summary": "",
        "real_indicators": [], "fake_indicators": [], "suspicious_regions": [], "loose": True,
    }


class DocShieldClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.transport = transport

    @property
    def configured(self) -> bool:
        return self.s.docshield_enabled and bool(self.s.docshield_base_url.strip())

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "ngrok-skip-browser-warning": "1"}
        if self.s.docshield_api_key.strip():
            scheme = f"{self.s.docshield_auth_scheme} " if self.s.docshield_auth_scheme else ""
            h[self.s.docshield_auth_header or "Authorization"] = scheme + self.s.docshield_api_key.strip()
        return h

    def _client(self, timeout: float) -> httpx.Client:
        return httpx.Client(
            base_url=self.s.docshield_base_url.strip().rstrip("/"),
            headers=self._headers(), timeout=timeout, transport=self.transport,
        )

    def ping(self) -> bool:
        if not self.configured:
            return False
        try:
            with self._client(5) as c:
                return c.get("/v1/models").status_code == 200
        except httpx.HTTPError:
            return False

    def analyze(self, content: bytes, mime: str, img: Image.Image) -> dict:
        if not self.configured:
            raise DocShieldError("DocShield is not configured (DOCSHIELD_BASE_URL is empty).")
        data_url, w, h = prepare_image(content, mime, img)
        body = {
            "model": self.s.docshield_model,
            "temperature": self.s.docshield_temperature,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": _user_prompt(w, h)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
        }
        if self.s.docshield_structured:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "image_authenticity", "strict": True, "schema": SCHEMA},
            }
        try:
            with self._client(self.s.docshield_timeout) as c:
                res = c.post("/v1/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise DocShieldError(f"Could not reach the DocShield server: {exc}") from exc
        if res.status_code >= 400:
            if "html" in res.headers.get("content-type", ""):
                raise DocShieldError(
                    f"DocShield server is offline (HTTP {res.status_code} with a web page; "
                    "check that LM Studio and the tunnel are running)."
                )
            raise DocShieldError(f"DocShield server returned {res.status_code}: {res.text[:300]}")
        try:
            raw = res.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise DocShieldError(f"DocShield returned an unexpected response: {res.text[:200]}") from exc
        if not raw:
            raise DocShieldError("DocShield returned an empty answer.")
        try:
            result = normalize(json.loads(raw))
        except (ValueError, AttributeError):
            result = parse_loose(raw)
        regions = normalize_regions(result.pop("suspicious_regions"), w, h)
        return {**result, "regions": regions, "model": self.s.docshield_model, "seen_size": [w, h]}
