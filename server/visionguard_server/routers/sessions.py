"""Monitoring sessions: request, stop, inspect, report."""
import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select

from visionguard_shared import SessionState, default_profile

from ..db import utcnow
from ..deps import Db, Reader, audit, owned, require
from ..models import Device, Event, MonitoringSession, Profile, User
from ..realtime.hub import hub
from ..schemas import Page, SessionIn, SessionOut
from ..security import new_secret, sha256
from ..services import analytics, reports
from ..services.sessions import counts_for, default_profile_row, event_out, request_message, session_out

router = APIRouter(prefix="/api/sessions", tags=["sessions"])
Manager = require("sessions.manage")
Exporter = require("reports.export")
OPEN = (SessionState.AWAITING_CONSENT.value, SessionState.ACTIVE.value)
PREVIEW_SECONDS = 60


def _publish(db, s: MonitoringSession) -> SessionOut:
    out = session_out(s, counts_for(db, [s.id])[s.id])
    hub.publish_threadsafe(s.org_id, {"type": "session", "session": out.model_dump(mode="json")})
    return out


def _like(text: str) -> str:
    return "%" + re.sub(r"([%_\\])", r"\\\1", text.strip()) + "%"


@router.get("", response_model=Page)
def list_sessions(user: Reader, db: Db, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=100),
                  state: str | None = None, q: Annotated[str | None, Query(max_length=100)] = None):
    base = select(MonitoringSession).where(MonitoringSession.org_id == user.org_id)
    if state == "open":
        base = base.where(MonitoringSession.state.in_(OPEN))
    elif state:
        base = base.where(MonitoringSession.state == state)
    if q and q.strip():
        base = base.where(or_(MonitoringSession.title.ilike(_like(q), escape="\\"),
                              MonitoringSession.subject_label.ilike(_like(q), escape="\\")))
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(MonitoringSession.id).subquery()))
    rows = db.scalars(base.order_by(MonitoringSession.created_at.desc()).offset((page - 1) * size).limit(size)).all()
    counts = counts_for(db, [s.id for s in rows])
    return Page(total=total, items=[session_out(s, counts[s.id]) for s in rows])


@router.post("", response_model=SessionOut, status_code=201)
def request_session(body: SessionIn, request: Request, db: Db, user: User = Manager):
    device = owned(db, Device, body.device_id, user)
    if device.revoked:
        raise HTTPException(404, "Not found")
    if not hub.online(device.id):
        raise HTTPException(409, "That device is offline. Start the VisionGuard Agent on it first")
    if db.scalar(select(MonitoringSession.id).where(MonitoringSession.device_id == device.id, MonitoringSession.state.in_(OPEN))):
        raise HTTPException(409, "That device already has a running or waiting session")
    profile = owned(db, Profile, body.profile_id, user) if body.profile_id else default_profile_row(db, user.org_id)
    s = MonitoringSession(org_id=user.org_id, device_id=device.id, created_by=user.id, state=SessionState.AWAITING_CONSENT.value,
                          title=body.title, subject_label=body.subject_label, profile_name=profile.name if profile else "Default",
                          profile=profile.config if profile else default_profile().model_dump(mode="json"))
    db.add(s)
    audit(db, "session.request", user=user, target=body.title or device.name, request=request, device=device.name)
    db.commit()
    db.refresh(s)
    hub.command(device.id, request_message(db, s))  # if this write is lost, `welcome` repeats it on reconnect
    return _publish(db, s)


@router.post("/{session_id}/stop", response_model=SessionOut)
def stop(session_id: str, request: Request, db: Db, user: User = Manager):
    s = owned(db, MonitoringSession, session_id, user)
    if s.state not in OPEN:
        raise HTTPException(409, "This session has already ended")
    s.stop_requested = True
    if s.state == SessionState.AWAITING_CONSENT:
        s.state, s.ended_at, s.end_reason = SessionState.CANCELLED.value, utcnow(), "cancelled_by_operator"
    audit(db, "session.stop", user=user, target=s.title or s.id, request=request)
    db.commit()
    hub.command(s.device_id, {"type": "session.stop", "session_id": s.id})  # offline agents receive it on reconnect
    return _publish(db, s)


@router.post("/{session_id}/preview")
def preview(session_id: str, request: Request, db: Db, user: User = Manager):
    """A one-minute token that opens the agent's loopback preview from this same computer."""
    s = owned(db, MonitoringSession, session_id, user)
    raw = new_secret()
    grant = {"type": "preview.grant", "session_id": s.id, "token_hash": sha256(raw), "expires_in": PREVIEW_SECONDS}
    if s.state != SessionState.ACTIVE or not hub.command(s.device_id, grant):
        raise HTTPException(409, "The session is not live")
    audit(db, "session.preview", user=user, target=s.title or s.id, request=request)
    db.commit()
    return {"token": raw, "expires_in": PREVIEW_SECONDS}


@router.get("/{session_id}", response_model=SessionOut)
def get_session(session_id: str, user: Reader, db: Db):
    s = owned(db, MonitoringSession, session_id, user)
    return session_out(s, counts_for(db, [s.id])[s.id])


@router.get("/{session_id}/report")
def report(session_id: str, user: Reader, db: Db):
    s = owned(db, MonitoringSession, session_id, user)
    data = analytics.session_report(db, s)
    return data | {"events": [event_out(e).model_dump(mode="json") for e in data["events"]],
                   "session": session_out(s, counts_for(db, [s.id])[s.id]), "profile": s.profile}


def _download(content: str | bytes, media: str, name: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/{session_id}/report.pdf")
def report_pdf(session_id: str, request: Request, db: Db, tz: str = "UTC", user: User = Exporter):
    s = owned(db, MonitoringSession, session_id, user)
    pdf = reports.session_pdf(s, analytics.session_report(db, s), user.organisation.name, analytics.zone(tz), user.name)
    audit(db, "report.pdf", user=user, target=s.title or s.id, request=request)
    db.commit()
    return _download(pdf, "application/pdf", f"session-{s.id[:8]}.pdf")


@router.get("/{session_id}/report.csv")
def report_csv(session_id: str, request: Request, db: Db, user: User = Exporter):
    s = owned(db, MonitoringSession, session_id, user)
    rows = db.scalars(select(Event).where(Event.session_id == s.id).order_by(Event.started_at)).all()
    audit(db, "report.csv", user=user, target=s.title or s.id, request=request)
    db.commit()
    return _download(reports.events_csv(rows), "text/csv; charset=utf-8", f"session-{s.id[:8]}.csv")
