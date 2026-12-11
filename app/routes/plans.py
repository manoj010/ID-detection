"""Plans: the limits the super admin gives to users (admin only)."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.models import Plan, new_id
from app.services import audit

router = APIRouter(prefix="/v1/plans", tags=["users"])


class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=191)
    monthly_checks: Optional[int] = Field(None, ge=0, description="null = no limit")
    max_apis: Optional[int] = Field(None, ge=0, description="null = no limit")
    trial_days: Optional[int] = Field(None, ge=1, le=3650, description="The account stops checking after this many days")


def _out(p: Plan) -> dict:
    return {"id": p.id, "name": p.name, "monthly_checks": p.monthly_checks, "max_apis": p.max_apis,
            "trial_days": p.trial_days}


def _get(db: Session, plan_id: str) -> Plan:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found")
    return plan


def _save(db: Session, plan: Plan, body: PlanIn, who: Principal, action: str) -> dict:
    name = body.name.strip()
    if db.scalar(select(Plan.id).where(Plan.name == name, Plan.id != plan.id)):
        raise HTTPException(422, f"A plan '{name}' already exists.")
    plan.name, plan.monthly_checks, plan.max_apis, plan.trial_days = name, body.monthly_checks, body.max_apis, body.trial_days
    db.add(plan)
    db.commit()
    audit.record(db, who, action, plan.name, body.model_dump())
    return _out(plan)


@router.get("")
def list_plans(db: Session = Depends(get_db)):
    return {"items": [_out(p) for p in db.scalars(select(Plan).order_by(Plan.created_at)).all()]}


@router.post("", status_code=201)
def create_plan(body: PlanIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    return _save(db, Plan(id=new_id()), body, principal, "plan created")


@router.put("/{plan_id}")
def update_plan(plan_id: str, body: PlanIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    return _save(db, _get(db, plan_id), body, principal, "plan changed")


@router.delete("/{plan_id}")
def delete_plan(plan_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Users keep the limits they already have."""
    plan = _get(db, plan_id)
    name = plan.name
    db.delete(plan)
    db.commit()
    audit.record(db, principal, "plan deleted", name)
    return {"deleted": True}
