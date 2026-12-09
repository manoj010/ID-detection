"""Rules and instructions for the checks: what DocShield is told, and tests on the fields it reads."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.engines.docshield import _user_prompt
from app.models import Rule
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
    """All rules, or with doc_type only the ones that apply to that document type."""
    rows = db.scalars(select(Rule).order_by(Rule.kind.desc(), Rule.created_at, Rule.name)).all()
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


@router.post("", status_code=201)
def create_rule(body: RuleIn, db: Session = Depends(get_db)):
    data = _clean(body.model_dump())
    rule = Rule(**data)
    db.add(rule)
    db.commit()
    return svc.serialize(rule)


@router.patch("/{rule_id}")
def update_rule(rule_id: str, body: RulePatch, db: Session = Depends(get_db)):
    rule = _get(db, rule_id)
    merged = {**svc.serialize(rule), **body.model_dump(exclude_unset=True)}
    data = _clean(merged)
    for k in ("name", "doc_type", "text", "field", "op", "pattern", "severity"):
        setattr(rule, k, data[k])
    rule.enabled = merged["enabled"]
    db.commit()
    return svc.serialize(rule)


@router.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: str, db: Session = Depends(get_db)):
    rule = _get(db, rule_id)
    if rule.builtin_key:
        raise HTTPException(409, "A default rule cannot be deleted; switch it off instead.")
    db.delete(rule)
    db.commit()
