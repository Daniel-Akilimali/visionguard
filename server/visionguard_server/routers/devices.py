"""Device registration (dashboard side) and device authentication (agent side)."""
import hmac
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select, update

from visionguard_shared import SessionState

from ..config import get_settings
from ..db import utcnow
from ..deps import Db, Reader, audit, client_ip, owned, require
from ..models import Device, MonitoringSession, Organisation, PairingCode, User
from ..realtime.hub import hub
from ..schemas import DeviceIn, DeviceOut, DeviceTokenIn, PairIn
from ..security import hash_pairing_code, issue_token, new_pairing_code, new_secret, pairing_by_ip, sha256

router = APIRouter(tags=["devices"])


def device_out(d: Device) -> DeviceOut:
    out = DeviceOut.model_validate(d)
    out.online, out.health = hub.online(d.id), hub.health(d.id)
    return out


@router.get("/api/devices", response_model=list[DeviceOut])
def list_devices(user: Reader, db: Db):
    rows = db.scalars(select(Device).where(Device.org_id == user.org_id, Device.revoked.is_(False)).order_by(Device.name))
    return [device_out(d) for d in rows]


@router.post("/api/devices/pairing-code", status_code=201)
def create_code(request: Request, db: Db, user: User = require("devices.manage")):
    code, minutes = new_pairing_code(), get_settings().pairing_code_minutes
    row = PairingCode(org_id=user.org_id, code_hash=hash_pairing_code(code), created_by=user.id,
                      expires_at=utcnow() + timedelta(minutes=minutes))
    db.add(row)
    audit(db, "device.pairing_code", user=user, request=request)
    db.commit()
    return {"code": code, "expires_at": row.expires_at}


@router.patch("/api/devices/{device_id}", response_model=DeviceOut)
def rename(device_id: str, body: DeviceIn, request: Request, db: Db, user: User = require("devices.manage")):
    d = owned(db, Device, device_id, user)
    d.name = body.name
    audit(db, "device.rename", user=user, target=d.name, request=request)
    db.commit()
    return device_out(d)


@router.delete("/api/devices/{device_id}", status_code=204)
def revoke(device_id: str, request: Request, db: Db, user: User = require("devices.manage")):
    """Cuts access at once. History stays until the retention period ends."""
    d = owned(db, Device, device_id, user)
    d.revoked = True
    db.execute(update(MonitoringSession).where(
        MonitoringSession.device_id == d.id, MonitoringSession.state.in_([SessionState.ACTIVE, SessionState.AWAITING_CONSENT])
    ).values(state=SessionState.INTERRUPTED.value, ended_at=utcnow(), end_reason="device_removed"))
    audit(db, "device.revoke", user=user, target=d.name, request=request)
    db.commit()
    hub.run(hub.kick_device(d.id))


@router.post("/api/agent/pair")
def pair(body: PairIn, request: Request, db: Db):
    if not pairing_by_ip.allow(client_ip(request)):
        raise HTTPException(429, "Too many pairing attempts. Wait five minutes and try again")
    now = utcnow()
    # A single conditional UPDATE makes the code strictly one-use, even under concurrent requests.
    row = db.execute(update(PairingCode).where(
        PairingCode.code_hash == hash_pairing_code(body.code), PairingCode.used_at.is_(None), PairingCode.expires_at > now
    ).values(used_at=now).returning(PairingCode.org_id)).first()
    if row is None:
        raise HTTPException(400, "This pairing code is wrong or has expired. Create a new one in the dashboard")
    secret = new_secret()
    d = Device(org_id=row.org_id, name=body.name, platform=body.platform, agent_version=body.agent_version, secret_hash=sha256(secret))
    db.add(d)
    db.flush()
    audit(db, "device.paired", org_id=d.org_id, actor_type="device", actor_id=d.id, actor_name=d.name, target=d.name, request=request)
    db.commit()
    return {"device_id": d.id, "device_secret": secret, "name": d.name, "organisation": db.get(Organisation, d.org_id).name}


@router.post("/api/agent/token")
def device_token(body: DeviceTokenIn, db: Db):
    d = db.get(Device, body.device_id)
    if d is None or d.revoked or not hmac.compare_digest(d.secret_hash, sha256(body.device_secret)):
        raise HTTPException(401, "Device not recognised")
    minutes = get_settings().device_token_minutes
    return {"access_token": issue_token(d.id, "agent", minutes), "expires_in": minutes * 60}
