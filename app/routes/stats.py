"""Dashboard numbers, the results table and its CSV export. Everyone sees only their own APIs.

Dates are Nepal days; the database keeps UTC.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.auth import Principal, staff_only, visible_profiles
from app.db import get_db
from app.models import ApiRequest, Check, Profile, User, utcnow
from app.services import usage
from app.services.checks import iso

router = APIRouter(prefix="/v1/stats", tags=["stats"])

EXPORT_LIMIT = 20000


def _range(start: date | None, end: date | None) -> tuple[date, date, datetime, datetime]:
    """The Nepal days asked for (default: the last 30), and the same span in UTC."""
    end = end or (utcnow() + usage.NEPAL).date()
    start = start or end - timedelta(days=29)
    if start > end:
        raise HTTPException(422, "The first date is after the last one.")
    if (end - start).days > 366:
        raise HTTPException(422, "Pick at most one year.")
    midnight = datetime.min.time()
    return (start, end, datetime.combine(start, midnight) - usage.NEPAL,
            datetime.combine(end + timedelta(days=1), midnight) - usage.NEPAL)


def _checks(db: Session, principal: Principal, since: datetime, until: datetime, profile: str | None):
    q = select(Check).where(Check.created_at >= since, Check.created_at < until)
    mine = visible_profiles(db, principal)
    if mine is not None:
        q = q.where(Check.profile_id.in_(mine))
    if profile:
        q = q.where(Check.profile_slug == profile)
    return q


def _average(values: list[int]) -> int | None:
    return round(sum(values) / len(values)) if values else None


@router.get("")
def summary(start: Optional[date] = None, end: Optional[date] = None, profile: Optional[str] = None,
            db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    start, end, since, until = _range(start, end)
    rows = db.execute(_checks(db, principal, since, until, profile).with_only_columns(
        Check.created_at, Check.profile_slug, Check.verdict, Check.flagged, Check.duration_ms, Check.status,
        Check.doc_type_hint, Check.review_doc_type, Check.rules)).all()

    log = select(ApiRequest).where(ApiRequest.created_at >= since, ApiRequest.created_at < until)
    mine = visible_profiles(db, principal)
    if mine is not None:  # by owner too, so calls to an API deleted since still count
        log = log.where((ApiRequest.owner_id == principal.user.id) | ApiRequest.profile_id.in_(mine))
    if profile:
        log = log.where(ApiRequest.profile_slug == profile)
    calls = db.scalars(log.order_by(ApiRequest.created_at.desc())).all()
    refused = [c for c in calls if c.status_code >= 400]

    days = {start + timedelta(days=i): [0, 0] for i in range((end - start).days + 1)}
    apis: dict[str, dict] = {}

    def api(slug: str | None) -> dict:
        return apis.setdefault(slug or "default", {"api": slug or "default", "documents": 0, "flagged": 0, "refused": 0, "ms": []})

    verdicts, types = Counter(), Counter()
    for r in rows:
        day = days.get((r.created_at + usage.NEPAL).date())
        if day:
            day[0] += 1
            day[1] += 1 if r.flagged else 0
        a = api(r.profile_slug)
        a["documents"] += 1
        a["flagged"] += 1 if r.flagged else 0
        if r.status == "done" and r.duration_ms:
            a["ms"].append(r.duration_ms)
        verdicts[r.verdict] += 1
        types[r.review_doc_type or r.doc_type_hint or ((r.rules or {}).get("doc_type") or {}).get("type") or "unknown"] += 1
    for c in refused:
        api(c.profile_slug)["refused"] += 1

    every_ms = [ms for a in apis.values() for ms in a["ms"]]
    out = {
        "start": start.isoformat(), "end": end.isoformat(),
        "totals": {"calls": len(calls), "refused": len(refused), "documents": len(rows),
                   "flagged": sum(1 for r in rows if r.flagged), "average_ms": _average(every_ms)},
        "by_day": [{"date": d.isoformat(), "documents": n, "flagged": f} for d, (n, f) in days.items()],
        "by_api": sorted(({**{k: v for k, v in a.items() if k != "ms"}, "average_ms": _average(a["ms"])} for a in apis.values()),
                         key=lambda a: (-a["documents"], a["api"])),
        "verdicts": dict(verdicts.most_common()),
        "doc_types": dict(types.most_common()),
        "recent_refusals": [{"at": iso(c.created_at), "api": c.profile_slug, "status": c.status_code, "error": c.error}
                            for c in refused[:10]],
        "usage": None,
    }
    if principal.user is not None and not principal.is_admin:
        u = db.get(User, principal.user.id)
        shared_ids = visible_profiles(db, principal) or []
        apis_count = (db.scalar(select(func.count()).select_from(Profile)
                                .where(Profile.id.in_(shared_ids), Profile.is_default.is_(False)))
                      if shared_ids else 0)
        on = get_settings().limits_enabled
        out["usage"] = {"used": usage.used(db, u.id), "apis": apis_count,
                        "limit": u.monthly_checks if on else None, "plan": u.plan_name if on else None,
                        "expires_at": iso(u.expires_at) if on else None, "max_apis": u.max_apis if on else None}
    return out


FIELDS = ["full_name_en", "full_name_np", "citizenship_number", "document_number", "date_of_birth_ad", "date_of_birth_bs"]


def _row(c: Check) -> dict:
    fields = (c.docshield or {}).get("fields") or {}
    return {
        "id": c.id, "created_at": iso(c.created_at), "api": c.profile_slug, "reference": c.external_ref,
        "document_type": c.doc_type, "verdict": c.verdict, "flagged": c.flagged,
        "reasons": "; ".join(str(x) for x in c.flag_reasons or []), "review": c.review_label,
        "duration_ms": c.duration_ms, **{k: fields.get(k) for k in FIELDS},
    }


def _filtered(db, principal, start, end, profile, verdict, flagged):
    start, end, since, until = _range(start, end)
    q = _checks(db, principal, since, until, profile)
    if verdict:
        q = q.where(Check.verdict == verdict)
    if flagged is not None:
        q = q.where(Check.flagged.is_(flagged))
    return start, end, q


@router.get("/results")
def results(start: Optional[date] = None, end: Optional[date] = None, profile: Optional[str] = None,
            verdict: Optional[str] = None, flagged: Optional[bool] = None,
            limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
            db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    _, _, q = _filtered(db, principal, start, end, profile, verdict, flagged)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(Check.created_at.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [_row(c) for c in rows]}


def _cell(value) -> str:
    """Text read off a document is not trusted: stop a spreadsheet running it as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@router.get("/export.csv")
def export(start: Optional[date] = None, end: Optional[date] = None, profile: Optional[str] = None,
           verdict: Optional[str] = None, flagged: Optional[bool] = None,
           db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    start, end, q = _filtered(db, principal, start, end, profile, verdict, flagged)
    rows = [_row(c) for c in db.scalars(q.order_by(Check.created_at.desc()).limit(EXPORT_LIMIT)).all()]
    columns = ["id", "created_at", "api", "reference", "document_type", "verdict", "flagged", "reasons", "review",
               "duration_ms", *FIELDS]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    writer.writerows([_cell(r[c]) for c in columns] for r in rows)
    return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",  # the BOM: Excel shows Nepali
                    headers={"Content-Disposition": f'attachment; filename="id-verify-{start}-to-{end}.csv"'})
