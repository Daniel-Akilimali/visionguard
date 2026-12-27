"""Monitoring profiles."""
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select, update

from visionguard_shared import default_profile

from ..deps import Db, Reader, audit, owned, require
from ..models import Device, Profile, User
from ..realtime.hub import hub
from ..schemas import ProfileIn, ProfileOut
from ..services.sessions import profile_message

router = APIRouter(prefix="/api/profiles", tags=["profiles"])
Manager = require("profiles.manage")


def _push_default(db, org_id: str) -> None:
    """Agents cache the default profile so sessions can start while offline."""
    message = {"type": "profile", "default_profile": profile_message(db, org_id)}
    for device_id in db.scalars(select(Device.id).where(Device.org_id == org_id, Device.revoked.is_(False))):
        if hub.online(device_id):
            hub.run(hub.send_device(device_id, message))


@router.get("", response_model=list[ProfileOut])
def list_profiles(user: Reader, db: Db):
    return db.scalars(select(Profile).where(Profile.org_id == user.org_id).order_by(Profile.is_default.desc(), Profile.name)).all()


@router.get("/template")
def template(_: Reader):
    return default_profile().model_dump(mode="json")


@router.post("", response_model=ProfileOut, status_code=201)
def create(body: ProfileIn, request: Request, db: Db, user: User = Manager):
    p = Profile(org_id=user.org_id, name=body.name, description=body.description, config=body.config.model_dump(mode="json"))
    db.add(p)
    audit(db, "profile.create", user=user, target=body.name, request=request)
    db.commit()
    return p


@router.put("/{profile_id}", response_model=ProfileOut)
def save(profile_id: str, body: ProfileIn, request: Request, db: Db, user: User = Manager):
    p = owned(db, Profile, profile_id, user)
    p.name, p.description, p.config = body.name, body.description, body.config.model_dump(mode="json")
    audit(db, "profile.update", user=user, target=body.name, request=request)
    db.commit()
    if p.is_default:
        _push_default(db, user.org_id)
    return p


@router.post("/{profile_id}/default", response_model=ProfileOut)
def make_default(profile_id: str, request: Request, db: Db, user: User = Manager):
    p = owned(db, Profile, profile_id, user)
    db.execute(update(Profile).where(Profile.org_id == user.org_id).values(is_default=False))
    p.is_default = True
    db.flush()
    db.execute(update(Profile).where(Profile.id == p.id).values(is_default=True))
    audit(db, "profile.default", user=user, target=p.name, request=request)
    db.commit()
    db.refresh(p)
    _push_default(db, user.org_id)
    return p


@router.delete("/{profile_id}", status_code=204)
def remove(profile_id: str, request: Request, db: Db, user: User = Manager):
    p = owned(db, Profile, profile_id, user)
    if p.is_default:
        raise HTTPException(409, "Choose another default profile before deleting this one")
    audit(db, "profile.delete", user=user, target=p.name, request=request)
    db.delete(p)
    db.commit()
