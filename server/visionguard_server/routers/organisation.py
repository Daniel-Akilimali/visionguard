"""Organisation settings, members, invitations and the audit log."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import delete, func, select

from ..db import utcnow
from ..deps import Db, Reader, audit, owned, require
from ..models import AuditLog, Invitation, RefreshToken, User
from ..realtime.hub import hub
from ..schemas import InviteIn, InviteOut, MemberIn, OrgIn, OrgOut, UserOut
from ..security import new_secret, sha256

router = APIRouter(prefix="/api/organisation", tags=["organisation"])
Admin = require("org.manage")


@router.get("", response_model=OrgOut)
def get_org(user: Reader):
    return user.organisation


@router.patch("", response_model=OrgOut)
def update_org(body: OrgIn, request: Request, db: Db, user: User = Admin):
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(user.organisation, k, v)
    audit(db, "organisation.update", user=user, request=request, **changes)
    db.commit()
    return user.organisation


@router.get("/members", response_model=list[UserOut])
def members(db: Db, user: User = Admin):
    return db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.created_at)).all()


@router.patch("/members/{user_id}", response_model=UserOut)
def update_member(user_id: str, body: MemberIn, request: Request, db: Db, user: User = Admin):
    member = owned(db, User, user_id, user)
    losing_admin = member.role == "admin" and member.active and (body.role not in (None, "admin") or body.active is False)
    if losing_admin:
        others = db.scalar(select(func.count()).select_from(User).where(
            User.org_id == user.org_id, User.role == "admin", User.active, User.id != member.id))
        if not others:
            raise HTTPException(409, "An organisation needs at least one active administrator")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(member, k, v)
    if body.active is False:
        db.execute(delete(RefreshToken).where(RefreshToken.user_id == member.id))
    audit(db, "member.update", user=user, target=member.email, request=request, **changes)
    db.commit()
    hub.run(hub.kick_user(member.id))  # live connections re-authenticate with the new role
    return member


@router.get("/invitations", response_model=list[InviteOut])
def invitations(db: Db, user: User = Admin):
    return db.scalars(select(Invitation).where(Invitation.org_id == user.org_id, Invitation.accepted_at.is_(None),
                                               Invitation.expires_at > utcnow()).order_by(Invitation.expires_at)).all()


@router.post("/invitations", status_code=201)
def invite(body: InviteIn, request: Request, db: Db, user: User = Admin):
    """Returns the invitation token once; the administrator passes the link on."""
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email, User.org_id == user.org_id)):
        raise HTTPException(409, "That person is already a member")
    raw = new_secret()
    db.execute(delete(Invitation).where(Invitation.org_id == user.org_id, Invitation.email == email, Invitation.accepted_at.is_(None)))
    row = Invitation(org_id=user.org_id, email=email, role=body.role, token_hash=sha256(raw), expires_at=utcnow() + timedelta(days=7))
    db.add(row)
    audit(db, "member.invite", user=user, target=email, request=request, role=body.role)
    db.commit()
    return {"token": raw, "invitation": InviteOut.model_validate(row)}


@router.delete("/invitations/{invite_id}", status_code=204)
def revoke_invitation(invite_id: str, request: Request, db: Db, user: User = Admin):
    row = owned(db, Invitation, invite_id, user)
    audit(db, "member.invite_revoked", user=user, target=row.email, request=request)
    db.delete(row)
    db.commit()


@router.get("/audit")
def audit_log(db: Db, page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200), user: User = require("audit.read")):
    base = select(AuditLog).where(AuditLog.org_id == user.org_id)
    rows = db.scalars(base.order_by(AuditLog.id.desc()).offset((page - 1) * size).limit(size)).all()
    return {"total": db.scalar(select(func.count()).select_from(base.subquery())),
            "items": [{"id": r.id, "at": r.at, "actor_type": r.actor_type, "actor": r.actor_name or r.actor_id or "system",
                       "action": r.action, "target": r.target, "ip": r.ip, "detail": r.detail} for r in rows]}
