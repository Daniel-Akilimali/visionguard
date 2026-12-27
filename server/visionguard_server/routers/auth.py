"""Registration, login, rotating refresh tokens."""
import uuid
from datetime import timedelta

from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from visionguard_shared import default_profile

from ..config import get_settings
from ..db import utcnow
from ..deps import PERMISSIONS, Db, Reader, allowed, audit, client_ip
from ..models import Invitation, Organisation, Profile, RefreshToken, User
from ..schemas import LoginIn, MeOut, PasswordIn, RegisterIn, TokenOut
from ..security import (hash_password, issue_token, login_by_account, login_by_ip, new_secret, register_by_ip, sha256,
                        verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])
COOKIE = "vg_refresh"
REUSE_GRACE = timedelta(seconds=20)  # two tabs refreshing at once is not theft


def me_out(user: User) -> MeOut:
    out = MeOut.model_validate(user)
    out.permissions = sorted(p for p in PERMISSIONS if allowed(user, p))
    return out


def _grant(db: Session, response: Response, user: User, family: str | None = None) -> TokenOut:
    s, raw = get_settings(), new_secret()
    db.add(RefreshToken(user_id=user.id, family=family or str(uuid.uuid4()), token_hash=sha256(raw),
                        expires_at=utcnow() + timedelta(days=s.refresh_token_days)))
    db.commit()
    response.set_cookie(COOKIE, raw, max_age=s.refresh_token_days * 86400, httponly=True, secure=s.production,
                        samesite="strict", path="/api/auth")
    return TokenOut(access_token=issue_token(user.id, "dashboard", s.access_token_minutes),
                    expires_in=s.access_token_minutes * 60, user=me_out(user))


@router.get("/options")
def options():
    return {"registration": get_settings().allow_registration}


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Db):
    if not register_by_ip.allow(client_ip(request)):
        raise HTTPException(429, "Too many attempts. Try again later")
    email = body.email.lower()
    invitation = None
    if body.invitation:
        invitation = db.scalar(select(Invitation).where(Invitation.token_hash == sha256(body.invitation)))
        if not invitation or invitation.accepted_at or invitation.expires_at < utcnow() or invitation.email != email:
            raise HTTPException(400, "This invitation is not valid for that email address, or it has expired")
        invitation.accepted_at = utcnow()
        org_id, role = invitation.org_id, invitation.role
    else:
        if not get_settings().allow_registration:
            raise HTTPException(403, "Registration is by invitation only")
        if not body.organisation:
            raise HTTPException(422, "Enter an organisation name")
        org = Organisation(name=body.organisation)
        db.add(org)
        db.flush()
        db.add(Profile(org_id=org.id, name="General purpose", is_default=True, description="Balanced defaults for one person at a desk",
                       config=default_profile().model_dump(mode="json")))
        org_id, role = org.id, "admin"
    user = User(org_id=org_id, email=email, name=body.name, password_hash=hash_password(body.password), role=role,
                last_login_at=utcnow())
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from None
    audit(db, "user.register", user=user, request=request, role=role)
    return _grant(db, response, user)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Db):
    email, ip = body.email.lower(), client_ip(request)
    if not login_by_ip.allow(ip) or not login_by_account.allow(f"{ip}|{email}"):
        raise HTTPException(429, "Too many sign-in attempts. Wait five minutes and try again")
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else None) or not user.active:
        if user:
            audit(db, "user.login_failed", user=user, request=request)
            db.commit()
        raise HTTPException(401, "Incorrect email or password")
    login_by_account.clear(f"{ip}|{email}")
    user.last_login_at = utcnow()
    audit(db, "user.login", user=user, request=request)
    return _grant(db, response, user)


@router.post("/refresh", response_model=TokenOut)
def refresh(response: Response, db: Db, vg_refresh: str | None = Cookie(None)):
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256(vg_refresh))) if vg_refresh else None
    if row is None or row.expires_at < utcnow():
        raise HTTPException(401, "Session expired")
    if row.used_at and utcnow() - row.used_at > REUSE_GRACE:
        # A rotated token came back: assume it was stolen and end every session derived from it.
        db.execute(delete(RefreshToken).where(RefreshToken.family == row.family))
        db.commit()
        raise HTTPException(401, "Session expired")
    user = db.get(User, row.user_id)
    if not user.active:
        raise HTTPException(401, "Session expired")
    row.used_at = row.used_at or utcnow()
    return _grant(db, response, user, row.family)


@router.post("/logout", status_code=204)
def logout(response: Response, db: Db, vg_refresh: str | None = Cookie(None)):
    if vg_refresh and (row := db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256(vg_refresh)))):
        db.execute(delete(RefreshToken).where(RefreshToken.family == row.family))
        db.commit()
    response.delete_cookie(COOKIE, path="/api/auth")


@router.get("/me", response_model=MeOut)
def me(user: Reader):
    return me_out(user)


@router.post("/password", response_model=TokenOut)
def change_password(body: PasswordIn, request: Request, response: Response, user: Reader, db: Db):
    if not login_by_account.allow(f"password|{user.id}"):
        raise HTTPException(429, "Too many attempts. Wait five minutes and try again")
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(400, "The current password is incorrect")
    user.password_hash = hash_password(body.new)
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))  # signs out other browsers
    audit(db, "user.password_changed", user=user, request=request)
    return _grant(db, response, user)
