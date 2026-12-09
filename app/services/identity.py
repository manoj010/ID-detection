"""Stage 3, steps 2-4: is this the same person as on the customer's earlier documents?

Customer = external_ref. The new document is compared with each earlier document of the same
customer (except ones staff marked fake): data first, then the face. The best face match across
all of them counts (the customer's gallery), so an old, faded citizenship photo does not raise a
flag when a recent NID already matches. It also looks for this citizenship number or face under
a different customer.
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Check
from app.rules import identity as rules
from app.services import qr as qr_service
from app.services.faces import from_blob

MAX_EARLIER = 20
FACE_ISSUES = {"face_mismatch", "face_weak_match", "face_weak_match_age_gap"}


def _iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def _fields(check: Check) -> dict:
    return ((check.docshield or {}).get("fields")) or {}


def _dedupe(issues: list[dict]) -> list[dict]:
    """One issue per code and field: the one against the most recent document (they come first)."""
    seen, out = set(), []
    for i in issues:
        key = (i["code"], i.get("field") or i["detail"])
        if key not in seen:
            seen.add(key)
            out.append(i)
    return out


def other_side(doc_type: str | None) -> str | None:
    """national_id_front -> national_id_back and back again; None for one-sided documents."""
    for a, b in (("_front", "_back"), ("_back", "_front")):
        if doc_type and doc_type.endswith(a):
            return doc_type[: -len(a)] + b
    return None


def card_pair(fields: dict, doc_type: str | None, qr: dict | None, earlier: list[Check]) -> dict | None:
    """Link this side with the most recent other side of the same card type sent by the customer.

    Citizenship certificates print the citizenship number on both sides. A National ID prints it
    (CC NUMBER) only on the back; the front's NIN can be looked for in the back's QR code."""
    side = other_side(doc_type)
    pair = next((e for e in earlier if (e.review_doc_type or e.doc_type_hint) == side), None) if side else None
    if pair is None:
        return None
    p_fields = rules.usable(_fields(pair), side)
    this_cn, other_cn = rules.citizenship_number(fields, doc_type), rules.citizenship_number(p_fields, side)
    result = {"check_id": pair.id, "side": side, "created_at": _iso(pair.created_at),
              "citizenship_number": None, "nin_in_qr": None, "status": "no_shared_number"}
    if this_cn and other_cn:
        same = this_cn == other_cn
        result["citizenship_number"] = {"this": this_cn, "other": other_cn, "status": "match" if same else "differs"}
        result["status"] = "linked" if same else "numbers_differ"
    # National ID: the front's NIN in the back's QR code, whichever side arrived second
    front_fields, back_qr = (fields, (pair.rules or {}).get("qr")) if doc_type.endswith("_front") else (p_fields, qr)
    in_qr = qr_service.contains_number(back_qr, front_fields.get("document_number"))
    if in_qr is not None:
        result["nin_in_qr"] = in_qr
        if result["status"] == "no_shared_number":
            result["status"] = "linked" if in_qr else "numbers_differ"
    return result


def check(db: Session, *, ref: str | None, fields: dict | None, doc_type: str | None,
          embedding: np.ndarray | None, image_sha256: str, qr: dict | None = None,
          exclude_id: str | None = None, s=None, profile_id: str | None = None) -> dict:
    s = s or get_settings()
    pf = [Check.profile_id == profile_id] if profile_id else []  # customers are per profile
    fields = rules.usable(fields or {}, doc_type)
    cn = rules.citizenship_number(fields, doc_type)
    age = rules.age_at_photo(fields, doc_type)
    result: dict = {"customer": ref, "citizenship_number": cn or None, "age_at_photo": age,
                    "documents": [], "best_face": None, "other_customers": {}, "issues": []}

    data_issues: list[dict] = []
    face_results: list[tuple[float, dict | None, str]] = []  # (similarity, issue, check_id)

    earlier = db.scalars(
        select(Check).where(Check.external_ref == ref, Check.id != (exclude_id or ""), Check.status == "done", *pf,
                            or_(Check.review_label.is_(None), Check.review_label != "fake"))
        .order_by(Check.created_at.desc()).limit(MAX_EARLIER)
    ).all() if ref else []

    for e in earlier:
        e_type = e.review_doc_type or e.doc_type_hint
        e_fields = _fields(e)
        per_field, issues = rules.compare_fields(fields, doc_type, e_fields, e_type) if fields and e_fields else ({}, [])
        clash = any(i["severity"] == "fail" for i in issues)
        for i in issues:
            i["check_id"] = e.id
        data_issues += issues

        face = None
        e_emb = from_blob(e.face_embedding)
        if embedding is not None and e_emb is not None:
            sim = float(np.dot(embedding, e_emb))
            e_age = rules.age_at_photo(e_fields, e_type)
            gap = round(abs(age - e_age), 1) if age is not None and e_age is not None else None
            status, issue = rules.judge_face(sim, gap, clash, s)
            if issue:
                issue["check_id"] = e.id
            face = {"similarity": round(sim, 3), "age_gap": gap, "status": status,
                    "face_url": f"/v1/checks/{e.id}/face"}
            face_results.append((sim, issue, e.id))

        result["documents"].append({
            "check_id": e.id, "doc_type": e_type, "created_at": _iso(e.created_at),
            "review": e.review_label, "fields": per_field, "face": face,
        })

    pair = card_pair(fields, doc_type, qr, earlier)
    result["card_pair"] = pair
    if pair and pair["status"] == "numbers_differ" and not (pair["citizenship_number"] or {}).get("status") == "differs":
        # a citizenship-number clash is already a fail above; this covers the NIN-in-QR case
        data_issues.append({"code": "card_sides_mismatch", "severity": "warn", "field": "card_pair",
                            "detail": "The front's number does not appear in the back's QR code: "
                                      "they may be two different cards."})

    face_issues: list[dict] = []
    if face_results:
        best_sim, best_issue, best_id = max(face_results, key=lambda r: r[0])
        result["best_face"] = {"check_id": best_id, "similarity": round(best_sim, 3)}
        # identity clashes always count; for the face itself the best match in the gallery decides
        face_issues = [i for _, i, _ in face_results if i and i["code"] not in FACE_ISSUES]
        if best_issue and best_issue["code"] in FACE_ISSUES:
            face_issues.append(best_issue)

    # Same citizenship number or same face under another customer
    def other(row_ref) -> bool:
        return not (ref and row_ref and row_ref == ref)

    if cn:
        rows = db.execute(select(Check.id, Check.external_ref)
                          .where(Check.citizenship_no == cn, Check.id != (exclude_id or ""), *pf)).all()
        hits = [{"check_id": cid, "external_ref": r} for cid, r in rows if other(r)]
        if hits:
            result["other_customers"]["citizenship_number"] = hits[:10]
            data_issues.append({"code": "citizenship_number_other_customer", "severity": "warn",
                                "detail": f"Citizenship number {cn} was also sent for another customer."})

    if embedding is not None:
        rows = db.execute(select(Check.id, Check.external_ref, Check.face_embedding, Check.image_sha256)
                          .where(Check.face_embedding.is_not(None), Check.id != (exclude_id or ""), *pf)).all()
        hits = []
        for cid, r, blob, sha in rows:
            if not other(r) or sha == image_sha256:  # the same file is reported by the duplicate check
                continue
            sim = float(np.dot(embedding, from_blob(blob)))
            if sim >= s.face_other_customer_threshold:
                hits.append({"check_id": cid, "external_ref": r, "similarity": round(sim, 3)})
        if hits:
            hits.sort(key=lambda h: -h["similarity"])
            result["other_customers"]["face"] = hits[:10]
            data_issues.append({"code": "face_on_other_customer", "severity": "warn",
                                "detail": f"The same face is on a document of another customer "
                                          f"(similarity {hits[0]['similarity']:.2f})."})

    result["issues"] = _dedupe(data_issues + face_issues)
    return result
