"""Signing in, your own account, and (superadmin) the other accounts."""

import secrets
from typing import Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import COOKIE, Principal, admin_only, require_key
from app.config import get_settings
from app.db import get_db
from app.models import Plan, Profile, ProfileAccess, User
from app.services import audit, mail, purge, signup, usage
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
    username: str = Field(max_length=64, description="The email address")
    password: str = Field(max_length=200)
    password_confirmation: str = Field(max_length=200)
    full_name: str = Field(max_length=191)
    company: str = Field(max_length=191)
    phone: str = Field(max_length=32)
    industry: str = Field(max_length=64)


class ForgotIn(BaseModel):
    username: str = Field(max_length=64)


class TokenIn(BaseModel):
    token: str = Field(max_length=100)


class NewPasswordIn(TokenIn):
    password: str = Field(max_length=200)


class ResetIn(BaseModel):
    password: str = Field(max_length=200)


def _out(u: User, db: Session | None = None) -> dict:
    out = {"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "created_at": iso(u.created_at),
           "plan_id": u.plan_id, "plan": u.plan_name, "monthly_checks": u.monthly_checks, "max_apis": u.max_apis,
           "expires_at": iso(u.expires_at), "must_change_password": u.must_change_password,
           "company": u.company, "phone": u.phone, "industry": u.industry, "selfie_access": u.selfie_access}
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
    address = request.client.host if request.client else "?"
    who = f"{address}:{body.username.strip().lower()}"
    if svc.too_many_failures(who) or svc.too_many_failures(address, svc.MAX_ADDRESS_FAILURES):
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    result = svc.login(db, body.username, body.password, who)
    if result is None:
        svc.count_attempt(address)
        audit.record(db, None, "sign-in failed", body.username.strip().lower())
        raise HTTPException(401, "Wrong email or password.")
    user, token = result
    if user.verify_pending and mail.enabled():
        svc.logout(db, token)
        if not svc.too_many_failures(f"mail:{user.id}", 3):
            svc.count_attempt(f"mail:{user.id}")
            mail.send_link(db, user, "verify")
        raise HTTPException(403, "Confirm your email first: open the link we sent to it.")
    audit.record(db, user, "signed in")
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
    return {"signup_enabled": get_settings().signup_enabled, "industries": signup.INDUSTRIES, "reset_enabled": mail.enabled()}


@auth_router.post("/signup", status_code=201)
def sign_up(body: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not get_settings().signup_enabled:
        raise HTTPException(403, "Sign-up is switched off. Ask the administrator for an account.")
    who = f"signup:{request.client.host if request.client else '?'}"
    if svc.too_many_failures(who):
        raise HTTPException(429, "Too many sign-ups from here. Wait a few minutes and try again.")
    if body.password != body.password_confirmation:
        raise HTTPException(422, "The two passwords are not the same.")
    try:
        user = signup.register(db, email=body.username, password=body.password, full_name=body.full_name,
                               company=body.company, phone=body.phone, industry=body.industry)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    svc.count_attempt(who)
    audit.record(db, user, "signed up", user.username, {"company": user.company})
    if mail.enabled():
        user.verify_pending = True
        db.commit()
        mail.send_link(db, user, "verify")
        return {"user": None, "verify": True}
    _, token = svc.login(db, user.username, body.password, who + ":login")
    _cookie(response, request, token, False)
    return {"user": _out(user)}


@auth_router.post("/forgot")
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    """The answer is the same whether or not there is such an account."""
    if not mail.enabled():
        raise HTTPException(403, "Password reset by email is not set up. Ask the administrator.")
    who = f"forgot:{request.client.host if request.client else '?'}"
    if svc.too_many_failures(who):
        raise HTTPException(429, "Too many requests. Wait a few minutes and try again.")
    svc.count_attempt(who)
    user = svc.by_name(db, body.username)
    if user is not None and "@" in user.username:
        mail.send_link(db, user, "reset")
        audit.record(db, None, "password reset asked", user.username)
    return {"sent": True}


@auth_router.post("/reset")
def reset_with_link(body: NewPasswordIn, db: Session = Depends(get_db)):
    user = mail.user_of(db, body.token, "reset")
    if user is None:
        raise HTTPException(422, "This link has been used or is too old. Ask for a new one.")
    try:
        svc.set_password(db, user, body.password)  # a refused password leaves the link usable
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    user.verify_pending = False  # they read the mail, so the address is theirs
    mail.spend(db, body.token)
    audit.record(db, user, "password reset by email", user.username)
    return {"changed": True}


@auth_router.post("/verify")
def verify_email(body: TokenIn, db: Session = Depends(get_db)):
    user = mail.user_of(db, body.token, "verify")
    if user is None:
        raise HTTPException(422, "This link has been used or is too old. Sign in to be sent a new one.")
    user.verify_pending = False
    mail.spend(db, body.token)
    audit.record(db, user, "email confirmed", user.username)
    return {"verified": True}


@auth_router.post("/logout")
def logout(response: Response, idv_session: Optional[str] = Cookie(default=None), db: Session = Depends(get_db)):
    svc.logout(db, idv_session)
    response.delete_cookie(COOKIE)
    return {"signed_out": True}


@auth_router.get("/me")
def me(principal: Principal = Depends(require_key), db: Session = Depends(get_db)):
    if principal.user is None:  # an API key, or login switched off
        return {"user": None, "limits_enabled": get_settings().limits_enabled}
    return {"user": _out(principal.user, db), "default_password": svc.has_default_password(principal.user),
            "limits_enabled": get_settings().limits_enabled}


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
    audit.record(db, user, "password changed", user.username)
    return {"changed": True}


@users_router.get("")
def list_users(db: Session = Depends(get_db)):
    return {"items": [_out(u, db) for u in db.scalars(select(User).order_by(User.created_at)).all()]}


@users_router.post("", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    plan = _plan(db, body.plan_id)
    password = body.password or secrets.token_urlsafe(9)
    try:
        user = svc.create(db, body.username, password, body.role, body.full_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    usage.assign(user, plan)
    user.must_change_password = body.must_change_password
    db.commit()
    audit.record(db, principal, "user created", user.username, {"role": user.role})
    return {**_out(user), **({} if body.password else {"temporary_password": password})}


class SelfieAccessIn(BaseModel):
    enabled: bool


@users_router.put("/{user_id}/selfie")
def set_selfie_access(user_id: str, body: SelfieAccessIn, db: Session = Depends(get_db),
                      principal: Principal = Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    user.selfie_access = body.enabled
    db.commit()
    audit.record(db, principal, "selfie access changed", user.username, {"enabled": body.enabled})
    return _out(user, db)


@users_router.put("/{user_id}/plan")
def set_plan(user_id: str, body: UserPlanIn, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    usage.assign(user, _plan(db, body.plan_id))
    db.commit()
    audit.record(db, principal, "plan assigned", user.username, {"plan": user.plan_name})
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
        user = _other(db, user_id, principal)
        svc.set_password(db, user, body.password)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    audit.record(db, principal, "password reset for user", user.username)
    return {"changed": True}


@users_router.delete("/{user_id}")
def delete_user(user_id: str, with_data: bool = False, db: Session = Depends(get_db),
                principal: Principal = Depends(admin_only)):
    """with_data also deletes the projects only this user is in, with their checks and images. It cannot be undone."""
    # deleting your own account is refused, so a superadmin always remains
    user = _other(db, user_id, principal)
    if not with_data:
        mine_ids = set(db.scalars(select(ProfileAccess.profile_id).where(ProfileAccess.user_id == user.id)).all())
        mine_ids |= set(db.scalars(select(Profile.id).where(Profile.owner_id == user.id, Profile.is_default.is_(False))).all())
        for pid in mine_ids:
            other = db.scalar(select(ProfileAccess.user_id).where(ProfileAccess.profile_id == pid,
                                                                 ProfileAccess.user_id != user.id).limit(1))
            if not other:
                raise HTTPException(409, "This user still has projects. Delete or unassign those first, or send with_data=true.")
    name = user.username
    try:
        removed = purge.delete_user(db, user)
    except purge.Busy as exc:
        raise HTTPException(409, str(exc))
    audit.record(db, principal, "user deleted", name, removed)
    return {"deleted": True, **removed}
