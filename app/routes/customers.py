"""A customer's documents side by side (customer = external_ref)."""

from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.auth import Principal, can_see, require_key, visible_profiles
from app.config import get_settings
from app.db import get_db
from app.models import Check, Profile
from app.rules import identity as rules
from app.services import profiles as profiles_svc
from app.services.checks import iso
from app.services.faces import from_blob

router = APIRouter(prefix="/v1/customers", tags=["customers"])

KEY_FIELDS = ["full_name_en", "full_name_np", "date_of_birth_ad", "date_of_birth_bs", "father_name",
              "mother_name", "citizenship_number", "document_number", "issue_date_ad", "issue_date_bs", "gender"]


@router.get("")
def list_customers(q: Optional[str] = None, profile: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                   db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """A customer is a ref within one profile."""
    stmt = (select(Check.external_ref, Check.profile_slug, func.count(Check.id), func.max(Check.created_at),
                   func.sum(case((Check.flagged.is_(True), 1), else_=0)))
            .where(Check.external_ref.is_not(None)).group_by(Check.external_ref, Check.profile_slug))
    mine = visible_profiles(db, principal)
    if mine is not None:
        stmt = stmt.where(Check.profile_id.in_(mine))
    if profile and principal.profile is None:
        stmt = stmt.where(Check.profile_slug == profile)
    if q:
        stmt = stmt.where(Check.external_ref.contains(q.strip()))
    rows = db.execute(stmt.order_by(func.max(Check.created_at).desc()).limit(limit)).all()
    return {"items": [{"external_ref": r, "profile": p, "documents": n, "flagged": int(f or 0), "last_at": iso(last)}
                      for r, p, n, last, f in rows]}


@router.get("/{ref:path}")  # a reference may contain "/"
def get_customer(ref: str, profile: Optional[str] = None, db: Session = Depends(get_db),
                 principal: Principal = Depends(require_key)):
    prof = principal.profile or (profiles_svc.by_slug(db, profile) if profile else None)
    if prof is None and principal.is_admin:
        prof = profiles_svc.default_profile(db)
    elif prof is None:  # a user who did not say which API: their own one that has this customer
        mine = visible_profiles(db, principal)
        found = db.scalar(select(Check.profile_id).where(Check.external_ref == ref, Check.profile_id.in_(mine)).limit(1))
        prof = db.get(Profile, found) if found else None
    if prof is None or not can_see(db, principal, prof.id):
        raise HTTPException(404, "No documents for this customer")
    checks = db.scalars(select(Check).where(Check.external_ref == ref, Check.profile_id == prof.id)
                        .order_by(Check.created_at.asc())).all()
    if not checks:
        raise HTTPException(404, "No documents for this customer")

    docs, embs = [], []
    for c in checks:
        doc_type = c.doc_type
        fields = rules.usable(((c.docshield or {}).get("fields")) or {}, doc_type)
        docs.append({
            "check_id": c.id,
            "doc_type": doc_type,
            "created_at": iso(c.created_at),
            "verdict": c.verdict,
            "flag_reasons": c.flag_reasons or [],
            "review": c.review_label,
            "image_url": f"/v1/checks/{c.id}/image",
            "face_url": f"/v1/checks/{c.id}/face" if c.face_crop_path else None,
            "age_at_photo": rules.age_at_photo(fields),
            "fields": {k: fields.get(k) for k in KEY_FIELDS if fields.get(k)},
            "identity_issues": ((c.rules or {}).get("identity") or {}).get("issues", []),
        })
        embs.append(from_blob(c.face_embedding))

    # Face similarity between every pair of documents (null where a document has no face)
    matrix = [[None if a is None or b is None else round(float(np.dot(a, b)), 3) for b in embs] for a in embs]
    s = profiles_svc.effective(db, prof).settings  # this profile's face thresholds
    pairs = []
    for i in range(len(embs)):
        for j in range(i + 1, len(embs)):
            if matrix[i][j] is None:
                continue
            sim = matrix[i][j]
            pairs.append({"a": docs[i]["check_id"], "b": docs[j]["check_id"], "similarity": sim,
                          "percent": rules.match_percent(sim),
                          "status": "match" if sim >= s.face_match_threshold
                          else "different" if sim < s.face_different_threshold else "unsure"})
    return {"external_ref": ref, "profile": prof.slug, "documents": docs, "face_similarity": matrix, "face_pairs": pairs}
