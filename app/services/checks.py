"""Run a document through the engines, combine their verdicts, and turn staff reviews into training samples."""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.engines import get_engines
from app.engines.docshield import drop_unprinted, drop_unprinted_claims
from app.engines.docuguard.model_loader import slugify_doc_type
from app.models import Profile, Check, TrainingSample, utcnow
from app.rules import fields as field_rules
from app.services import confidence, doctype, duplicates, faces, identity, instructions, ocr_compare, profiles, qr, selfie
from app.services.registry import lookup_for

log = logging.getLogger(__name__)

# Front and back of a card look nothing alike, so each side is its own type (and its own model).
DOC_TYPES = [
    "citizenship_front", "citizenship_back",
    "national_id_front", "national_id_back",
    "passport",
    "selfie", "passport_photo",
    "drivers_license_front", "drivers_license_back",
    "other",
]


def normalize_doc_type(value: str | None) -> str | None:
    value = (value or "").strip()
    return slugify_doc_type(value) if value else None


def normalize_fraud_type(value: str | None) -> str | None:
    value = re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower()).strip("_")
    return value or None


PHOTO_WORDS = re.compile(r"photo|face|portrait|picture|passport[- ]size|holder", re.I)


def fix_regions(docshield: dict | None, face: dict | None, width: int, height: int) -> None:
    """DocShield's boxes are rough. A box about the holder's photo is replaced by the face detector's
    (exact), and boxes too thin to mean anything (under 1% of the image) are dropped."""
    if not docshield or not docshield.get("regions"):
        return
    photo = ((face or {}).get("photo") or {}).get("bbox")
    out = []
    for r in docshield["regions"]:
        if photo and width and height and PHOTO_WORDS.search(f"{r.get('label', '')}"):
            x1, y1, x2, y2 = photo
            r = {**r, "left": round(100 * max(0, x1) / width, 2), "top": round(100 * max(0, y1) / height, 2),
                 "width": round(100 * (min(width, x2) - max(0, x1)) / width, 2),
                 "height": round(100 * (min(height, y2) - max(0, y1)) / height, 2), "box_from": "face_detector"}
        if r["width"] < 1 or r["height"] < 1:
            continue
        out.append(r)
    docshield["regions"] = out


def combine(docshield: dict | None, docshield_error: str | None,
            docuguard: dict | None, docuguard_error: str | None,
            rules: dict | None = None) -> tuple[str, bool, list[str], list[str]]:
    """Return (verdict, flagged, flag_reasons, notes).

    suspected_fake: an engine says fake, or a rule found evidence of tampering
    inconclusive:   nothing fake, but an engine failed or a rule needs a person to look
    likely_real:    nothing to flag
    """
    reasons: list[str] = []
    notes: list[str] = []
    rules = rules or {}
    # an engine that answered with less confidence than its bar is not trusted to say fake either
    unsure = set((rules.get("confidence") or {}).get("low", []))

    if docshield and docshield.get("verdict") == "fake" and "docshield" not in unsure:
        reasons.append("docshield_fake")
    if docuguard and docuguard.get("verdict") == "fake" and "docuguard" not in unsure:
        reasons.append("docuguard_fake")
    issues = [i for key in ("fields", "face", "qr", "identity", "confidence", "ocr", "doc_type", "liveness", "selfie_match") for i in (rules.get(key) or {}).get("issues", [])]
    for issue in issues:
        if issue["severity"] == "fail" and issue["code"] not in reasons:
            reasons.append(issue["code"])
    fake = bool(reasons)

    warnings = [i["code"] for i in issues if i["severity"] == "warn"]
    if (rules.get("duplicates") or {}).get("other_customers"):
        warnings.append("duplicate_image")
    reasons += [w for w in dict.fromkeys(warnings) if w not in reasons]
    notes += [f"{i['code']}" for i in issues if i["severity"] == "note"]

    if docshield_error:
        reasons.append("docshield_unavailable")
    if docuguard_error:
        reasons.append("docuguard_unavailable")
    if docuguard and docuguard.get("fallback"):
        notes.append(f"docuguard_not_trained_for:{docuguard.get('judged_as')}")

    ran = [r for r in (docshield, docuguard) if r]
    if rules.get("photo_only"):
        # a plain photo has no document to judge: it passes when its face matches another document of the person
        docs = (rules.get("identity") or {}).get("documents") or []
        ran = [True] if any(((d.get("face") or {}).get("status") == "match") for d in docs) else []
        if (rules.get("liveness") or {}).get("status") == "live":
            ran = [True]  # taken live through a selfie link: nothing else is needed to trust the photo
        if not ran and "face_not_found" not in warnings:
            notes.append("no_face_match_yet")
    if fake:
        verdict = "suspected_fake"
    elif docshield_error or docuguard_error or warnings or not ran:
        verdict = "inconclusive"
    else:
        verdict = "likely_real"
    return verdict, verdict != "likely_real", reasons, notes


def create_check(db: Session, *, content: bytes, doc_type: str | None, external_ref: str | None,
                 source: str, callback_url: str | None = None, profile=None) -> Check:
    """Save the image and a 'processing' row; the engines run in process_check."""
    stored, image = storage.save(content, "uploads")
    profile = profile or profiles.default_profile(db)
    check = Check(
        profile_id=profile.id,
        profile_slug=profile.slug,
        external_ref=(external_ref or "").strip()[:191] or None,
        source=source,
        doc_type_hint=normalize_doc_type(doc_type),
        image_path=stored.rel_path,
        image_sha256=stored.sha256,
        image_mime=stored.mime,
        width=stored.width,
        height=stored.height,
        status="processing",
        verdict="processing",
        flagged=False,
        flag_reasons=[],
        notes=[],
        phash=duplicates.dhash(image),
        callback_url=callback_url,
    )
    db.add(check)
    db.commit()
    return check


def doc_type_result(used, source, type_info, docuguard, fields, photo_only) -> dict:
    """How the type was settled, and any conflict between it and the text on the card."""
    out = {"type": used, "source": source, "issues": []}
    if type_info:
        out["confidence"] = type_info.get("confidence")
        out["evidence"] = type_info.get("evidence")
        if type_info.get("error"):
            out["error"] = type_info["error"]
        if type_info.get("source") == "detected" and not type_info.get("adopted"):
            out["guess"] = type_info.get("guess")
            if type_info.get("guess") != "other":  # a clear "something else" needs no alarm; a shaky guess does
                out["issues"].append({"code": "doc_type_uncertain", "severity": "warn",
                                      "detail": f"The text check could not tell the type (best guess {type_info.get('guess')}, "
                                                 f"{type_info.get('confidence')}% sure). Choose the type when you review it."})
    if not photo_only:
        out["issues"] += doctype.crosscheck(used, source, fields)
    guess = ((docuguard or {}).get("doc_type") or {}).get("predicted")
    if guess:
        out["docuguard_guess"] = guess
    return out


# Which stages of a running check are finished, for the progress display. In memory: one server process.
PROGRESS: dict[str, dict] = {}


def _pct_box(bbox, width: int | None, height: int | None) -> list[float] | None:
    if not (bbox and width and height):
        return None
    x1, y1, x2, y2 = bbox
    left, top = max(0, x1), max(0, y1)
    return [round(100 * left / width, 2), round(100 * top / height, 2),
            round(100 * (min(width, x2) - left) / width, 2),
            round(100 * (min(height, y2) - top) / height, 2)]


def step_result(name: str, out, ms: int, check: Check) -> dict:
    """What one finished step found, small enough to show while the others are still running."""
    result: dict = {"step": name, "ms": ms}
    if name in ("docshield", "docuguard"):
        result["verdict"] = (out or {}).get("verdict") or "failed"
        if name == "docshield":  # the words it read, so the screen can show them while the rest still runs
            result["fields"] = {k: v for k, v in ((out or {}).get("fields") or {}).items() if v}
    elif name == "face":
        face = out[0] if out else {}
        photo = face.get("photo") or {}
        ghost = face.get("ghost") or {}
        result["status"] = face.get("status", "unavailable")
        result["faces_found"] = face.get("faces_found", 0)
        if photo.get("score") is not None:
            result["score"] = photo["score"]
        box = _pct_box(photo.get("bbox"), check.width, check.height)
        if box:
            result["box"] = box
        ghost_box = _pct_box(ghost.get("bbox"), check.width, check.height)
        if ghost_box:
            result["ghost_box"] = ghost_box
            result["ghost_match"] = ghost.get("match")
    return result


def process_check(db: Session, check: Check) -> Check:
    """Run every engine and rule on a stored check and record the verdict."""
    started = time.monotonic()
    profile = db.get(Profile, check.profile_id) if check.profile_id else None
    eff = profiles.effective(db, profile)
    settings = eff.settings  # the global settings with this profile's changes on top
    engines = get_engines()
    content = storage.absolute(check.image_path).read_bytes()
    image = storage.open_image(check.image_path)
    hint, ref = check.doc_type_hint, check.external_ref
    notes: list[str] = []
    timings: dict[str, int] = {}
    progress = PROGRESS[check.id] = {"steps": [], "done": [], "results": []}
    # No type given: DocShield names it first (a short question), so every later step knows what it is judging
    type_info = None
    if not hint and settings.docshield_enabled and getattr(engines.docshield, "configured", False):
        progress["steps"] = ["type"]
        t0 = time.monotonic()
        type_info = doctype.detect(lambda: engines.docshield.classify(content, check.image_mime, image))
        timings["type"] = int((time.monotonic() - t0) * 1000)
        progress["results"].append(step_result("type", type_info, timings["type"], check))
        progress["done"].append("type")
        if type_info and type_info.get("adopted"):
            hint = type_info["type"]
    source = "given" if check.doc_type_hint else (type_info or {}).get("source", "unknown")
    photo_only = hint in faces.PHOTO_ONLY_TYPES  # a selfie or passport-size photo: only the face is checked
    prompt_rules = instructions.prompt_instructions(db, hint, eff.rules)
    field_tests = instructions.active_rules(db, hint, "field", eff.rules)

    def timed(name, fn, *args):
        t = time.monotonic()
        out = None
        try:
            out = fn(*args)
            return out
        finally:
            timings[name] = int((time.monotonic() - t) * 1000)
            progress["results"].append(step_result(name, out, timings[name], check))
            progress["done"].append(name)

    runs = {"docshield": settings.docshield_enabled and not photo_only,
            "ocr": settings.ocr_enabled and not photo_only and engines.ocr is not None and engines.ocr.configured,
            "docuguard": settings.docuguard_enabled and not photo_only,
            "face": settings.face_enabled and engines.face is not None}
    progress["steps"] = progress["steps"] + [k for k, on in runs.items() if on] + ["rules"]

    # DocShield (a remote LLM, 25-40 s) and the text reader run while the local engines work
    with ThreadPoolExecutor(max_workers=2) as pool:
        ocr_future = None
        if photo_only:
            notes.append("photo_only")
        elif settings.ocr_enabled:
            if engines.ocr is not None and engines.ocr.configured:
                ocr_future = pool.submit(timed, "ocr", engines.ocr.read, content, check.image_mime, image, hint)
            else:
                notes.append("ocr_not_configured")
        ds_future = (pool.submit(timed, "docshield", engines.docshield.analyze, content, check.image_mime, image, hint, prompt_rules)
                     if settings.docshield_enabled and not photo_only else None)
        if ds_future is None and not photo_only:
            notes.append("docshield_disabled")

        docuguard = docuguard_error = None
        if photo_only:
            pass
        elif settings.docuguard_enabled:
            try:
                docuguard = timed("docuguard", engines.docuguard.run, image, hint, lookup_for(db))
            except Exception as exc:  # an engine failure must not fail the check
                log.warning("DocuGuard failed: %s", exc)
                docuguard_error = str(exc)
        else:
            notes.append("docuguard_disabled")

        face = face_embedding = face_crop = None
        if settings.face_enabled and engines.face is not None:
            face, face_embedding, face_crop = timed("face", faces.analyze, engines.face, image, hint, settings)
        else:
            notes.append("face_disabled")

        docshield = docshield_error = None
        if ds_future is not None:
            try:
                docshield = ds_future.result()
            except Exception as exc:
                log.warning("DocShield failed: %s", exc)
                docshield_error = str(exc)

        ocr = ocr_error = None
        if ocr_future is not None:
            try:
                ocr = ocr_future.result()
            except Exception as exc:
                log.warning("Text reader failed: %s", exc)
                ocr_error = str(exc)

    fix_regions(docshield, face, check.width, check.height)
    drop_unprinted_claims(docshield, hint)
    drop_unprinted((ocr or {}).get("fields"), hint)
    ds_fields = (docshield or {}).get("fields")
    # Both readers: compare them, and use the merged fields for the rules. Otherwise DocShield's alone.
    ocr_result = None
    if ocr_future is not None:
        ocr_result = ocr_compare.compare(ds_fields, (ocr or {}).get("fields"), ocr_error, settings.ocr_prefer)
    fields = (ocr_result or {}).get("merged") or ds_fields
    if ocr_result and ocr_result["status"] == "compared" and not docshield:
        notes.append("fields_from_text_reader_only")
    field_result = field_rules.check(fields, hint) if fields is not None else None
    if field_result:
        field_result["applied"] = []  # every rule that was tried, so a result can name what passed too
        for rule in field_tests:
            found = instructions.check_fields([rule], fields)
            field_result["issues"] += found
            field_result["applied"].append({"name": rule.name, "ok": not found, "severity": rule.severity,
                                            "own": bool(rule.profile_id)})
    rules = {
        "duplicates": duplicates.find(db, phash=check.phash, sha256=check.image_sha256, external_ref=ref,
                                      max_distance=settings.duplicate_max_distance, exclude_id=check.id,
                                      profile_id=check.profile_id),
        "fields": field_result,
        "instructions": [r["name"] for r in prompt_rules],
        "face": face,
        "qr": None if photo_only else qr.read(image, hint, fields),
        "photo_only": photo_only,
        "doc_type": doc_type_result(hint, source, type_info, docuguard, fields, photo_only),
        "profile": {"slug": check.profile_slug, "changed": sorted((eff.profile.overrides or {}) if eff.profile and not eff.profile.is_default else {})},
        "ocr": ocr_result and {k: v for k, v in ocr_result.items() if k != "merged"},
    }
    rules["identity"] = identity.check(db, ref=ref, fields=fields, doc_type=hint,
                                       embedding=faces.from_blob(face_embedding), image_sha256=check.image_sha256,
                                       qr=rules["qr"], exclude_id=check.id, s=settings, profile_id=check.profile_id)
    rules.update(selfie.for_check(db, check, faces.from_blob(face_embedding), settings))
    rules["confidence"] = confidence.check(eff.bars, docshield, docuguard, None if photo_only else face)  # a plain photo is judged by its match, not by how sure the detector is
    verdict, flagged, reasons, more_notes = combine(docshield, docshield_error, docuguard, docuguard_error, rules)

    check.status = "done"
    check.verdict = verdict
    check.flagged = flagged
    check.flag_reasons = reasons
    check.notes = notes + more_notes
    check.docshield = docshield
    check.docshield_error = docshield_error
    check.docuguard = docuguard
    check.docuguard_error = docuguard_error
    check.rules = rules
    check.face_embedding = face_embedding
    check.face_crop_path = face_crop
    check.citizenship_no = rules["identity"]["citizenship_number"]
    check.duration_ms = int((time.monotonic() - started) * 1000)
    check.timings = {**timings, "total": check.duration_ms}
    db.commit()
    PROGRESS.pop(check.id, None)
    return check


def run_check(db: Session, *, content: bytes, doc_type: str | None,
              external_ref: str | None, source: str, callback_url: str | None = None, profile=None) -> Check:
    """Create and process in one go (the synchronous API)."""
    check = create_check(db, content=content, doc_type=doc_type, external_ref=external_ref,
                         source=source, callback_url=callback_url, profile=profile)
    return process_check(db, check)


def review(db: Session, check: Check, *, label: str, doc_type: str, fraud_type: str | None,
           note: str | None, by: str, train: bool = True) -> TrainingSample | None:
    """Record the decision. With train (the super admin) it becomes this check's training sample, replacing
    any earlier one; without (a user) it waits for approval and an earlier sample is dropped."""
    if label not in ("real", "fake"):
        raise ValueError("label must be 'real' or 'fake'")
    slug = normalize_doc_type(doc_type)
    if not slug:
        raise ValueError("doc_type is required")
    fraud = normalize_fraud_type(fraud_type) if label == "fake" else None

    check.review_status = "reviewed"
    check.review_label = label
    check.review_doc_type = slug
    check.review_fraud_type = fraud
    check.review_note = (note or "").strip() or None
    check.reviewed_by = by
    check.reviewed_at = utcnow()

    if selfie.is_liveness_only(db, check.id):  # not a document: there is nothing to train from it
        db.commit()
        return None
    sample = db.scalars(select(TrainingSample).where(TrainingSample.check_id == check.id)).first()
    if not train:
        check.training_status = "pending"
        path = sample.image_path if sample else None
        if sample:
            db.delete(sample)
        db.commit()
        if path and not db.scalar(select(TrainingSample.id).where(TrainingSample.image_path == path)):
            storage.absolute(path).unlink(missing_ok=True)
        return None
    if check.training_status:
        check.training_status = "approved"
    if sample is None:
        sample = TrainingSample(
            check_id=check.id,
            source="review",
            image_path=storage.copy_to(check.image_path, "samples"),
            image_sha256=check.image_sha256,
            width=check.width,
            height=check.height,
        )
        db.add(sample)
    sample.doc_type = slug
    sample.doc_slug = slug
    sample.label = label
    sample.fraud_type = fraud
    sample.created_by = by
    db.commit()
    return sample


def serialize(check: Check, sample_id: str | None = None) -> dict:
    return {
        "id": check.id,
        "external_ref": check.external_ref,
        "profile": check.profile_slug,
        "source": check.source,
        "doc_type_hint": check.doc_type_hint,
        "doc_type": check.doc_type_hint or ((check.rules or {}).get("doc_type") or {}).get("type"),
        "verdict": check.verdict,
        "flagged": check.flagged,
        "flag_reasons": check.flag_reasons or [],
        "notes": check.notes or [],
        "docshield": check.docshield,
        "docshield_error": check.docshield_error,
        "docuguard": check.docuguard,
        "docuguard_error": check.docuguard_error,
        "rules": check.rules,
        "image": {"width": check.width, "height": check.height, "mime": check.image_mime,
                  "sha256": check.image_sha256, "url": f"/v1/checks/{check.id}/image"},
        "face_url": f"/v1/checks/{check.id}/face" if check.face_crop_path else None,
        "status": check.status or "done",
        "progress": PROGRESS.get(check.id) if check.status == "processing" else None,
        "callback": {"url": check.callback_url, "status": check.callback_status} if check.callback_url else None,
        "duration_ms": check.duration_ms,
        "timings": check.timings,
        "review": {
            "status": check.review_status,
            "label": check.review_label,
            "doc_type": check.review_doc_type,
            "fraud_type": check.review_fraud_type,
            "note": check.review_note,
            "by": check.reviewed_by,
            "at": iso(check.reviewed_at),
            "training_sample_id": sample_id,
            "training_status": check.training_status,
        },
        "created_at": iso(check.created_at),
    }


def iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None
