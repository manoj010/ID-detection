"""Rules and instructions for the checks: what DocShield is told, and tests on the fields it reads."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.engines.docshield import _user_prompt
from app.models import ConfidenceRule, Rule
from app.services import audit
from app.services import confidence as conf_svc
from app.services import instructions as svc
from app.services.checks import DOC_TYPES, normalize_doc_type

router = APIRouter(prefix="/v1/rules", tags=["rules"])


class RuleIn(BaseModel):
    name: str = Field(max_length=191)
    kind: Literal["prompt", "field"]
    doc_type: Optional[str] = Field(None, description="Empty = every document. 'citizenship' = both sides.")
    text: str = Field("", description="prompt: the instruction. field: the message when the test fails.")
    field: Optional[str] = Field(None, description="field rules: field name(s), comma-separated, or *")
    op: Optional[str] = None
    pattern: Optional[str] = Field(None, max_length=255)
    severity: Literal["fail", "warn", "note"] = "fail"
    enabled: bool = True
    created_by: Optional[str] = None


class RulePatch(BaseModel):
    name: Optional[str] = Field(None, max_length=191)
    doc_type: Optional[str] = None
    text: Optional[str] = None
    field: Optional[str] = None
    op: Optional[str] = None
    pattern: Optional[str] = Field(None, max_length=255)
    severity: Optional[Literal["fail", "warn", "note"]] = None
    enabled: Optional[bool] = None


class TryIn(BaseModel):
    doc_type: Optional[str] = None
    fields: dict = Field(default_factory=dict, description="Field values, as DocShield would read them")


def _get(db: Session, rule_id: str) -> Rule:
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(404, "Rule not found")
    return rule


def _clean(data: dict) -> dict:
    try:
        return svc.clean(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
def list_rules(doc_type: Optional[str] = None, db: Session = Depends(get_db)):
    """All global rules, or with doc_type only the ones that apply to that document type."""
    rows = db.scalars(select(Rule).where(Rule.profile_id.is_(None)).order_by(Rule.kind.desc(), Rule.created_at, Rule.name)).all()
    if doc_type:
        dt = normalize_doc_type(doc_type)
        rows = [r for r in rows if svc.applies(r, dt)]
    return {
        "items": [svc.serialize(r) for r in rows],
        "options": {
            "doc_types": DOC_TYPES, "fields": svc.RULE_FIELDS,
            "ops": {k: {"help": v[0], "needs_value": v[1]} for k, v in svc.OPS.items()},
            "severities": list(svc.SEVERITIES),
        },
    }


class ConfidenceIn(BaseModel):
    min_confidence: float = Field(ge=0, le=100)
    enabled: bool = True
    updated_by: Optional[str] = None


def _conf_out(r: ConfidenceRule) -> dict:
    return {"module": r.module, "label": conf_svc.MODULES[r.module], "min_confidence": r.min_confidence, "enabled": r.enabled}


@router.get("/confidence")
def list_confidence(db: Session = Depends(get_db)):
    """The minimum confidence (percent) each module needs for its 'real' answer to count without review."""
    rows = {r.module: r for r in db.scalars(select(ConfidenceRule)).all()}
    return {"items": [_conf_out(rows[m]) for m in conf_svc.MODULES if m in rows]}


@router.put("/confidence/{module}")
def set_confidence(module: str, body: ConfidenceIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    if module not in conf_svc.MODULES:
        raise HTTPException(404, f"Unknown module. Use one of: {', '.join(conf_svc.MODULES)}")
    row = db.get(ConfidenceRule, module) or ConfidenceRule(module=module)
    row.min_confidence, row.enabled, row.updated_by = body.min_confidence, body.enabled, body.updated_by
    db.add(row)
    db.commit()
    audit.record(db, principal, "confidence bar changed", module, {"min": row.min_confidence, "enabled": row.enabled})
    return _conf_out(row)


@router.get("/prompt-preview")
def prompt_preview(doc_type: Optional[str] = None, db: Session = Depends(get_db)):
    """Exactly what DocShield is asked for this document type, with the rules that are on now."""
    dt = normalize_doc_type(doc_type)
    instr = svc.prompt_instructions(db, dt)
    return {"doc_type": dt, "rules": [i["name"] for i in instr], "prompt": _user_prompt(1000, 700, dt, instr)}


@router.post("/try")
def try_rules(body: TryIn, db: Session = Depends(get_db)):
    """Run the enabled field rules on field values you type in. Nothing is saved."""
    dt = normalize_doc_type(body.doc_type)
    return {"issues": svc.check_fields(svc.active_rules(db, dt, "field"), body.fields)}


@router.post("/reset-defaults")
def reset_defaults(db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Put every default rule back as shipped (text, on/off, severity). Your own rules are not touched."""
    count = svc.seed_defaults(db, reset=True)
    audit.record(db, principal, "default rules reset")
    return {"reset": count}


@router.post("", status_code=201)
def create_rule(body: RuleIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    data = _clean(body.model_dump())
    rule = Rule(**data)
    db.add(rule)
    db.commit()
    audit.record(db, principal, "rule added", rule.name, {"text": rule.text, "pattern": rule.pattern})
    return svc.serialize(rule)


@router.patch("/{rule_id}")
def update_rule(rule_id: str, body: RulePatch, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    rule = _get(db, rule_id)
    merged = {**svc.serialize(rule), **body.model_dump(exclude_unset=True)}
    data = _clean(merged)
    for k in ("name", "doc_type", "text", "field", "op", "pattern", "severity"):
        setattr(rule, k, data[k])
    rule.enabled = merged["enabled"]
    db.commit()
    audit.record(db, principal, "rule changed", rule.name, body.model_dump(exclude_unset=True))
    return svc.serialize(rule)


@router.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    rule = _get(db, rule_id)
    if rule.builtin_key:
        raise HTTPException(409, "A default rule cannot be deleted; switch it off instead.")
    name = rule.name
    db.delete(rule)
    db.commit()
    audit.record(db, principal, "rule deleted", name)
