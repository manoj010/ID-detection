"""Profiles: a use case (kyc, insurance...) with its own settings.

A profile stores only what differs from the defaults ("overrides"):

    {"confidence": {"docshield": 90, "docuguard": 90, "face": false},   # percent; false = no bar
     "face": {"match_threshold": 0.4, ...},                            # see FACE_FIELDS
     "rules": {"min_age_at_issue": {"pattern": "18", "enabled": true, "severity": "warn"}},
     "doc_types": ["citizenship_front", "selfie"],                     # empty/absent = all
     "ocr_enabled": true,
     "callback_secret": "..."}

effective() merges them over the global settings, rules and confidence bars for one check. The default
profile has no overrides: it is the defaults themselves (edited in the Rules and Settings tabs).
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Check, Profile, ProfileKey, Rule, Template, utcnow
from app.services import confidence

DEFAULT_SLUG = "default"

# override name -> (Settings attribute, minimum, maximum)
FACE_FIELDS = {
    "match_threshold": ("face_match_threshold", 0.0, 1.0),
    "match_threshold_aged": ("face_match_threshold_aged", 0.0, 1.0),
    "different_threshold": ("face_different_threshold", 0.0, 1.0),
    "large_age_gap_years": ("face_large_age_gap_years", 1.0, 80.0),
    "ghost_min_similarity": ("face_ghost_min_similarity", -1.0, 1.0),
    "other_customer_threshold": ("face_other_customer_threshold", 0.0, 1.0),
}
TOP_KEYS = {"confidence", "face", "rules", "doc_types", "ocr_enabled", "callback_secret"}
RULE_KEYS = {"enabled", "pattern", "severity"}

# The templates a new installation starts with. After that they are rows the super admin edits.
PRESETS = {
    "kyc": {"name": "KYC (strict)", "overrides": {
        "confidence": {"docshield": 90, "docuguard": 90, "face": 80},
        "rules": {"min_age_at_issue": {"pattern": "16"}}}},
    "insurance": {"name": "Insurance", "overrides": {
        "confidence": {"docshield": 85, "docuguard": 80, "face": 75},
        "rules": {"min_age_at_issue": {"pattern": "18"}}}},
    "relaxed": {"name": "Relaxed (low risk)", "overrides": {
        "confidence": {"docshield": 70, "docuguard": 70, "face": 70}}},
}


# ── Rows ─────────────────────────────────────────────────────────────────

def seed_defaults(db: Session) -> Profile:
    """The default profile, and every older check belongs to it."""
    default = db.scalars(select(Profile).where(Profile.is_default.is_(True))).first()
    if default is None:
        default = Profile(slug=DEFAULT_SLUG, name="Default", is_default=True, overrides={})
        db.add(default)
        db.commit()
    db.execute(update(Check).where(Check.profile_id.is_(None)).values(profile_id=default.id, profile_slug=default.slug))
    db.commit()
    return default


def default_profile(db: Session) -> Profile:
    return db.scalars(select(Profile).where(Profile.is_default.is_(True))).first() or seed_defaults(db)


def by_slug(db: Session, slug: str | None) -> Profile | None:
    return db.scalars(select(Profile).where(Profile.slug == slug)).first() if slug else None


def clean_slug(value: str | None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")[:64]
    if not slug:
        raise ValueError("A profile needs a short name for its slug (letters, digits, dashes), for example kyc.")
    return slug


def free_slug(db: Session, slug: str, username: str) -> str:
    """slug, or when it is taken slug-username (then -2, -3...)."""
    if not by_slug(db, slug):
        return slug
    base = clean_slug(f"{slug[:40]}-{username}")[:60]
    candidate, n = base, 2
    while by_slug(db, candidate):
        candidate, n = f"{base}-{n}", n + 1
    return candidate


# ── Templates ────────────────────────────────────────────────────────────

def seed_templates(db: Session) -> None:
    """Only while there is no template at all, so the super admin's edits and deletions stay."""
    if db.scalar(select(Template.id).limit(1)):
        return
    for slug, preset in PRESETS.items():
        db.add(Template(slug=slug, name=preset["name"], overrides=preset["overrides"]))
    db.commit()


def template_by_slug(db: Session, slug: str | None) -> Template | None:
    return db.scalars(select(Template).where(Template.slug == slug)).first() if slug else None


def copy_of(db: Session, template: Template) -> dict:
    """The template's overrides for a new API, without rules that have since been deleted."""
    overrides = dict(template.overrides or {})
    if overrides.get("rules"):
        known = {k for r in db.scalars(select(Rule)).all() for k in (r.id, r.builtin_key) if k}
        overrides["rules"] = {k: v for k, v in overrides["rules"].items() if k in known}
    return overrides


# ── Keys ─────────────────────────────────────────────────────────────────

def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(db: Session, profile: Profile, label: str | None) -> tuple[ProfileKey, str]:
    plain = "idv_" + secrets.token_urlsafe(30)
    row = ProfileKey(profile_id=profile.id, key_hash=_hash(plain), prefix=plain[:8], label=(label or "").strip()[:191] or None)
    db.add(row)
    db.commit()
    return row, plain


def resolve_key(db: Session, plain: str | None) -> Profile | None:
    """The profile a key belongs to, or None."""
    if not plain or not plain.startswith("idv_"):
        return None
    row = db.scalars(select(ProfileKey).where(ProfileKey.key_hash == _hash(plain))).first()
    if row is None:
        return None
    if row.last_used_at is None or utcnow() - row.last_used_at > timedelta(minutes=1):
        row.last_used_at = utcnow()
        db.commit()
    return db.get(Profile, row.profile_id)


def any_keys(db: Session) -> bool:
    return db.scalars(select(ProfileKey.id).limit(1)).first() is not None


# ── Overrides ────────────────────────────────────────────────────────────

def _number(value, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}.")
    return float(value)


def validate(db: Session, overrides: dict | None) -> dict:
    """The overrides, checked and tidied. Raises ValueError with a message for the user."""
    from app.services.checks import DOC_TYPES, normalize_doc_type
    from app.services.instructions import SEVERITIES

    ov = overrides or {}
    if not isinstance(ov, dict):
        raise ValueError("overrides must be an object.")
    unknown = set(ov) - TOP_KEYS
    if unknown:
        raise ValueError("Unknown setting: " + ", ".join(sorted(unknown)) + ".")
    out: dict = {}

    for module, value in (ov.get("confidence") or {}).items():
        if module not in confidence.MODULES:
            raise ValueError(f"Unknown module '{module}' (use {', '.join(confidence.MODULES)}).")
        out.setdefault("confidence", {})[module] = False if value is False else _number(value, f"confidence.{module}", 1, 100)

    for name, value in (ov.get("face") or {}).items():
        if name not in FACE_FIELDS:
            raise ValueError(f"Unknown face setting '{name}' (use {', '.join(FACE_FIELDS)}).")
        _, lo, hi = FACE_FIELDS[name]
        out.setdefault("face", {})[name] = _number(value, f"face.{name}", lo, hi)

    rules = {r.builtin_key or r.id: r for r in db.scalars(select(Rule)).all()}
    rules.update({r.id: r for r in rules.values()})
    for key, change in (ov.get("rules") or {}).items():
        rule = rules.get(key)
        if rule is None:
            raise ValueError(f"No rule '{key}'.")
        if not isinstance(change, dict) or set(change) - RULE_KEYS or not change:
            raise ValueError(f"Rule '{key}': use enabled, pattern and/or severity.")
        item: dict = {}
        if "enabled" in change:
            if not isinstance(change["enabled"], bool):
                raise ValueError(f"Rule '{key}': enabled must be true or false.")
            item["enabled"] = change["enabled"]
        if "severity" in change:
            if change["severity"] not in SEVERITIES:
                raise ValueError(f"Rule '{key}': severity must be fail, warn or note.")
            item["severity"] = change["severity"]
        if "pattern" in change:
            pattern = str(change["pattern"]).strip()
            if rule.op == "min_age_at_issue":
                if not pattern.isdigit() or not 1 <= int(pattern) <= 120:
                    raise ValueError(f"Rule '{key}': the minimum age must be a whole number from 1 to 120.")
            elif rule.op in ("matches", "not_matches"):
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"Rule '{key}': not a valid pattern ({exc}).")
            elif rule.op == "min_length" and not pattern.isdigit():
                raise ValueError(f"Rule '{key}': the minimum length must be a whole number.")
            elif rule.pattern is None and rule.op not in ("min_age_at_issue",):
                raise ValueError(f"Rule '{key}' has no value to change.")
            item["pattern"] = pattern
        out.setdefault("rules", {})[rule.builtin_key or rule.id] = item

    if ov.get("doc_types"):
        types = [normalize_doc_type(t) for t in ov["doc_types"]]
        bad = [t for t in types if t not in DOC_TYPES]
        if bad:
            raise ValueError("Unknown document type: " + ", ".join(str(b) for b in bad) + ".")
        out["doc_types"] = list(dict.fromkeys(types))

    if "ocr_enabled" in ov and ov["ocr_enabled"] is not None:
        if not isinstance(ov["ocr_enabled"], bool):
            raise ValueError("ocr_enabled must be true or false.")
        out["ocr_enabled"] = ov["ocr_enabled"]

    if ov.get("callback_secret"):
        out["callback_secret"] = str(ov["callback_secret"])[:191]
    return out


@dataclass
class Effective:
    """What one check runs with: the global values with the profile's overrides on top."""
    profile: Profile | None
    settings: Settings
    bars: dict[str, float]
    rules: dict = field(default_factory=dict)
    doc_types: list[str] = field(default_factory=list)
    callback_secret: str | None = None


def _overrides(profile: Profile | None) -> dict:
    return {} if profile is None or profile.is_default else (profile.overrides or {})


def effective(db: Session, profile: Profile | None) -> Effective:
    ov = _overrides(profile)
    updates = {FACE_FIELDS[k][0]: v for k, v in (ov.get("face") or {}).items() if k in FACE_FIELDS}
    if "ocr_enabled" in ov:
        updates["ocr_enabled"] = ov["ocr_enabled"]
    bars = confidence.thresholds(db)
    for module, value in (ov.get("confidence") or {}).items():
        if value is False:
            bars.pop(module, None)
        elif module in confidence.MODULES:
            bars[module] = float(value)
    return Effective(profile=profile, settings=get_settings().model_copy(update=updates), bars=bars,
                     rules=ov.get("rules") or {}, doc_types=list(ov.get("doc_types") or []),
                     callback_secret=ov.get("callback_secret"))


def describe(db: Session, profile: Profile) -> dict:
    """Every setting with its default, its value for this profile, and whether it is overridden. Secrets are not shown."""
    from app.services.checks import DOC_TYPES

    ov = _overrides(profile)
    base = get_settings()
    eff = effective(db, profile)
    base_bars = confidence.thresholds(db)

    conf = {}
    for module, label in confidence.MODULES.items():
        o = (ov.get("confidence") or {}).get(module)
        conf[module] = {"label": label, "default": base_bars.get(module), "value": eff.bars.get(module),
                        "overridden": module in (ov.get("confidence") or {}), "off": o is False}
    face = {}
    for name, (attr, lo, hi) in FACE_FIELDS.items():
        face[name] = {"default": getattr(base, attr), "value": getattr(eff.settings, attr),
                      "overridden": name in (ov.get("face") or {}), "min": lo, "max": hi}
    rules = []
    for r in db.scalars(select(Rule).where(Rule.kind == "field").order_by(Rule.created_at, Rule.name)).all():
        o = (ov.get("rules") or {}).get(r.builtin_key or r.id, {})
        rules.append({"key": r.builtin_key or r.id, "name": r.name, "op": r.op, "field": r.field, "doc_type": r.doc_type,
                      "default_enabled": r.enabled, "enabled": o.get("enabled", r.enabled),
                      "default_pattern": r.pattern, "pattern": o.get("pattern", r.pattern),
                      "default_severity": r.severity, "severity": o.get("severity", r.severity),
                      "overridden": bool(o)})
    return {
        "slug": profile.slug, "name": profile.name, "is_default": profile.is_default,
        "confidence": conf, "face": face, "rules": rules,
        "doc_types": {"all": DOC_TYPES, "allowed": eff.doc_types},
        "ocr_enabled": {"default": base.ocr_enabled, "value": eff.settings.ocr_enabled, "overridden": "ocr_enabled" in ov},
        "callback_secret_set": bool(ov.get("callback_secret")),
        "overrides": {k: v for k, v in ov.items() if k != "callback_secret"},
    }
