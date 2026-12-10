"""Signing in, your own account, and (superadmin) the other accounts."""

import secrets
from typing import Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth import COOKIE, Principal, admin_only, require_key
from app.config import get_settings
from app.db import get_db
from app.models import Plan, Profile, ProfileAccess, User
from app.services import usage
from app.services import users as svc
from app.services.checks import iso

auth_router = APIRouter(prefix="/v1/auth", tags=["account"])
users_router = APIRouter(prefix="/v1/users", tags=["users"])


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)
    remember: bool = False


class AccountIn(BaseModel):
    full_name: Optional[str] = Field(None, max_length=191)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class UserIn(BaseModel):
    username: str = Field(max_length=64)
    password: Optional[str] = Field(None, max_length=200, description="Left empty: one is made and returned once")
    role: str = "user"
    full_name: Optional[str] = Field(None, max_length=191)
    plan_id: Optional[str] = None
    must_change_password: bool = False


class UserPlanIn(BaseModel):
    plan_id: Optional[str] = Field(None, description="null = no limits")


class SignupIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)
    full_name: Optional[str] = Field(None, max_length=191)


class ResetIn(BaseModel):
    password: str = Field(max_length=200)


def _out(u: User, db: Session | None = None) -> dict:
    out = {"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "created_at": iso(u.created_at),
           "plan_id": u.plan_id, "plan": u.plan_name, "monthly_checks": u.monthly_checks, "max_apis": u.max_apis,
           "expires_at": iso(u.expires_at), "must_change_password": u.must_change_password}
    if db is not None:
        out["used_this_month"] = usage.used(db, u.id)
    return out


def _plan(db: Session, plan_id: str | None) -> Plan | None:
    if not plan_id:
        return None
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(422, "No such plan.")
    return plan


def _signed_in(principal: Principal = Depends(require_key)) -> User:
    if principal.user is None:
        raise HTTPException(403, "Sign in with a user account to do that.")
    return principal.user


@auth_router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    who = f"{request.client.host if request.client else '?'}:{body.username.strip().lower()}"
    if svc.too_many_failures(who):
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    result = svc.login(db, body.username, body.password, who)
    if result is None:
        raise HTTPException(401, "Wrong username or password.")
    user, token = result
    # without "keep me signed in" the browser drops the cookie when it closes
    _cookie(response, request, token, body.remember)
    return {"user": _out(user)}


def _cookie(response: Response, request: Request, token: str, remember: bool) -> None:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    is_https = request.url.scheme == "https" or proto == "https"
    response.set_cookie(COOKIE, token, max_age=svc.SESSION_DAYS * 86400 if remember else None, httponly=True,
                        samesite="strict", secure=is_https)


@auth_router.get("/config")
def sign_in_options():
    return {"signup_enabled": get_settings().signup_enabled}


@auth_router.post("/signup", status_code=201)
def sign_up(body: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not get_settings().signup_enabled:
        raise HTTPException(403, "Sign-up is switched off. Ask the administrator for an account.")
    plan = db.scalars(select(Plan).order_by(Plan.created_at).limit(1)).first()
    if plan is None:  # an account with no plan would have no limits at all
        raise HTTPException(403, "Sign-up is not ready: the administrator has not made a plan yet.")
    who = f"signup:{request.client.host if request.client else '?'}"
    if svc.too_many_failures(who):
        raise HTTPException(429, "Too many sign-ups from here. Wait a few minutes and try again.")
    try:
        user = svc.create(db, body.username, body.password, "user", body.full_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    svc.count_attempt(who)
    usage.assign(user, plan)
    db.commit()
    _, token = svc.login(db, user.username, body.password, who + ":login")
    _cookie(response, request, token, False)
    return {"user": _out(user)}


@auth_router.post("/logout")
def logout(response: Response, idv_session: Optional[str] = Cookie(default=None), db: Session = Depends(get_db)):
    svc.logout(db, idv_session)
    response.delete_cookie(COOKIE)
    return {"signed_out": True}


@auth_router.get("/me")
def me(principal: Principal = Depends(require_key), db: Session = Depends(get_db)):
    if principal.user is None:  # an API key, or login switched off
        return {"user": None}
    return {"user": _out(principal.user, db), "default_password": svc.has_default_password(principal.user)}


@auth_router.put("/me")
def update_me(body: AccountIn, user: User = Depends(_signed_in), db: Session = Depends(get_db)):
    user = db.get(User, user.id)
    user.full_name = (body.full_name or "").strip() or None
    db.commit()
    return {"user": _out(user)}


@auth_router.post("/password")
def change_password(body: PasswordIn, user: User = Depends(_signed_in),
                    idv_session: Optional[str] = Cookie(default=None), db: Session = Depends(get_db)):
    user = db.get(User, user.id)
    if not svc.check_password(body.current_password, user.password_hash):
        raise HTTPException(422, "The current password is wrong.")
    try:
        svc.set_password(db, user, body.new_password, keep_session=idv_session)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"changed": True}


@users_router.get("")
def list_users(db: Session = Depends(get_db)):
    return {"items": [_out(u, db) for u in db.scalars(select(User).order_by(User.created_at)).all()]}


@users_router.post("", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db)):
    plan = _plan(db, body.plan_id)
    password = body.password or secrets.token_urlsafe(9)
    try:
        user = svc.create(db, body.username, password, body.role, body.full_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    usage.assign(user, plan)
    user.must_change_password = body.must_change_password
    db.commit()
    return {**_out(user), **({} if body.password else {"temporary_password": password})}


@users_router.put("/{user_id}/plan")
def set_plan(user_id: str, body: UserPlanIn, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    usage.assign(user, _plan(db, body.plan_id))
    db.commit()
    return _out(user, db)


def _other(db: Session, user_id: str, principal: Principal) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if principal.user is not None and principal.user.id == user.id:
        raise HTTPException(409, "Use My account for your own account.")
    return user


@users_router.post("/{user_id}/password")
def reset_password(user_id: str, body: ResetIn, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    try:
        svc.set_password(db, _other(db, user_id, principal), body.password)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"changed": True}


@users_router.delete("/{user_id}")
def delete_user(user_id: str, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    # deleting your own account is refused, so a superadmin always remains
    user = _other(db, user_id, principal)
    if db.scalar(select(Profile.id).where(Profile.owner_id == user.id).limit(1)):
        raise HTTPException(409, "This user still has APIs. Delete or unassign those first.")
    db.execute(delete(ProfileAccess).where(ProfileAccess.user_id == user.id))
    svc.end_sessions(db, user)
    db.delete(user)
    db.commit()
    return {"deleted": True}
