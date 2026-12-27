"""Session/event rules shared by the REST API, the device channel and maintenance."""
from __future__ import annotations

import logging
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from visionguard_shared import EventRecord, MonitoringProfile, OutboxItem, SessionRecord, SessionState

from ..config import get_settings
from ..db import utcnow
from ..models import AuditLog, Device, Event, MonitoringSession, Organisation, Profile, RateHit, RefreshToken, User
from ..realtime.hub import hub
from ..schemas import EventOut, SessionOut

log = logging.getLogger(__name__)
# CANCELLED is not final: the person may accept at the same moment an operator cancels. The session
# is then recorded truthfully as active, and `pending_stops` ends it straight away.
FINAL = {SessionState.ENDED, SessionState.DECLINED}


def counts_for(db: Session, ids: list[str]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {i: {"green": 0, "yellow": 0, "red": 0} for i in ids}
    if ids:
        for sid, sev, n in db.execute(select(Event.session_id, Event.severity, func.count())
                                      .where(Event.session_id.in_(ids)).group_by(Event.session_id, Event.severity)):
            result[sid][sev] = n
    return result


def session_out(s: MonitoringSession, counts: dict[str, int] | None = None) -> SessionOut:
    out = SessionOut.model_validate(s)
    out.device_name, out.device_online, out.counts = s.device.name, hub.online(s.device), counts or {}
    return out


def event_out(e: Event, model=EventOut):
    out = model.model_validate(e)
    out.session_title, out.subject_label, out.device_name = e.session.title, e.session.subject_label, e.session.device.name
    return out


def default_profile_row(db: Session, org_id: str) -> Profile | None:
    return db.scalar(select(Profile).where(Profile.org_id == org_id, Profile.is_default))


def profile_message(db: Session, org_id: str) -> dict | None:
    p = default_profile_row(db, org_id)
    return {"id": p.id, "name": p.name, "config": p.config} if p else None


def request_message(db: Session, s: MonitoringSession) -> dict:
    creator = db.get(User, s.created_by) if s.created_by else None
    org = db.get(Organisation, s.org_id)
    record = SessionRecord(id=s.id, revision=s.revision, state=SessionState(s.state), origin="cloud", title=s.title,
                           subject_label=s.subject_label, profile_name=s.profile_name,
                           profile=MonitoringProfile.model_validate(s.profile))
    return {"type": "session.request", "record": record.model_dump(mode="json"),
            "requested_by": creator.name if creator else "", "organisation": org.name}


def welcome(db: Session, device: Device) -> dict:
    """Everything the agent may have missed while offline."""
    rows = db.scalars(select(MonitoringSession).where(
        MonitoringSession.device_id == device.id,
        MonitoringSession.state.in_([SessionState.AWAITING_CONSENT, SessionState.ACTIVE, SessionState.INTERRUPTED])))
    requests, stop = [], []
    for s in rows:
        if s.state == SessionState.AWAITING_CONSENT:
            requests.append(request_message(db, s))
        elif s.stop_requested:
            stop.append(s.id)
    return {"type": "welcome", "default_profile": profile_message(db, device.org_id), "requests": requests, "stop": stop}


def ingest(db: Session, device_id: str, org_id: str, items: list[dict]) -> tuple[list, list, list[dict]]:
    """Apply a batch of agent records. Returns (acknowledged, rejected, dashboard messages)."""
    acked, rejected, published = [], [], []
    for raw in items:
        try:
            item = OutboxItem.model_validate(raw)
        except ValidationError:
            rejected.append("malformed item")
            continue
        try:
            with db.begin_nested():
                handler = _ingest_session if item.kind == "session" else _ingest_event
                message = handler(db, device_id, org_id, item.payload)
            if message:
                published.append(message)
        except (ValidationError, PermissionError, LookupError, IntegrityError) as exc:
            # Permanently unacceptable: acknowledge so it cannot block the queue, and report it.
            rejected.append(f"{item.kind} {str(item.payload.get('id'))[:36]}: {type(exc).__name__}")
            log.warning("rejected record from device %s: %s", device_id, rejected[-1])
        acked.append([item.seq, item.revision])
    db.commit()
    return acked, rejected, [m() for m in published]


def _ingest_session(db: Session, device_id: str, org_id: str, payload: dict):
    rec = SessionRecord.model_validate(payload)
    row = db.get(MonitoringSession, rec.id)
    if row is None:
        row = MonitoringSession(id=rec.id, org_id=org_id, device_id=device_id, origin="local", revision=0,
                                title=rec.title, subject_label=rec.subject_label, profile_name=rec.profile_name,
                                profile=rec.profile.model_dump(mode="json"), state=rec.state)
        db.add(row)
    elif row.device_id != device_id:
        raise PermissionError("session belongs to another device")
    if rec.revision <= row.revision or row.state in FINAL:
        return None
    row.revision, row.state = rec.revision, rec.state.value
    row.consent_at, row.started_at, row.ended_at = rec.consent_at, rec.started_at, rec.ended_at
    row.end_reason, row.camera_name, row.camera_resolution = rec.end_reason, rec.camera_name, rec.camera_resolution
    db.flush()
    db.add(AuditLog(org_id=org_id, actor_type="device", actor_id=device_id, action=f"session.{rec.state.value}",
                    target=rec.id, detail={"reason": rec.end_reason} if rec.end_reason else {}))
    return lambda: {"type": "session", "session": session_out(row, counts_for(db, [row.id])[row.id]).model_dump(mode="json")}


def _ingest_event(db: Session, device_id: str, org_id: str, payload: dict):
    rec = EventRecord.model_validate(payload)
    session = db.get(MonitoringSession, rec.session_id)
    if session is None or session.device_id != device_id:
        raise LookupError("unknown session")
    row = db.get(Event, rec.id)
    is_new, old_severity = row is None, row.severity if row else None
    if row is None:
        row = Event(id=rec.id, org_id=org_id, session_id=session.id, revision=0, category=rec.category.value,
                    type=rec.type.value, started_at=rec.started_at, severity=rec.severity.value)
        db.add(row)
    elif row.session_id != session.id:
        raise PermissionError("event belongs to another session")
    if rec.revision <= row.revision:
        return None
    # Only machine-generated columns are touched: a late update never disturbs a human review.
    row.revision, row.severity, row.ended_at = rec.revision, rec.severity.value, rec.ended_at
    row.duration_s, row.occurrences = rec.duration_s, rec.occurrences
    row.confidence, row.details = rec.confidence, rec.details
    db.flush()
    change = "opened" if is_new else "escalated" if old_severity != row.severity else "updated"
    live = rec.ended_at is None or (utcnow() - rec.started_at) < timedelta(seconds=30)
    return lambda: {"type": "event", "change": change, "notify": live and change != "updated" and row.severity != "green",
                    "event": event_out(row).model_dump(mode="json")}


def pending_stops(db: Session, device_id: str) -> list[str]:
    return list(db.scalars(select(MonitoringSession.id).where(
        MonitoringSession.device_id == device_id, MonitoringSession.state == SessionState.ACTIVE,
        MonitoringSession.stop_requested)))


def mark_interrupted(db: Session, online_ids: set[str]) -> list[MonitoringSession]:
    """Sessions whose device vanished. If it returns, its own records restore the true state."""
    if get_settings().cluster and not db.scalar(select(func.pg_try_advisory_xact_lock(7238001))):
        return []  # another instance is doing it
    cutoff = utcnow() - timedelta(seconds=get_settings().device_offline_grace_s)
    rows = [s for s in db.scalars(select(MonitoringSession).where(MonitoringSession.state == SessionState.ACTIVE))
            if s.device_id not in online_ids and (s.device.last_seen_at is None or s.device.last_seen_at < cutoff)]
    for s in rows:
        s.state, s.ended_at, s.end_reason = SessionState.INTERRUPTED.value, s.device.last_seen_at, "device_unreachable"
        db.add(AuditLog(org_id=s.org_id, actor_type="system", action="session.interrupted", target=s.id,
                        detail={"reason": "device_unreachable"}))
    db.commit()
    return rows


def resume_if_reported(db: Session, session_id: str, device_id: str) -> MonitoringSession | None:
    """A heartbeat proves an 'interrupted' session is still running."""
    s = db.get(MonitoringSession, session_id)
    if s and s.device_id == device_id and s.state == SessionState.INTERRUPTED and s.end_reason == "device_unreachable":
        s.state, s.ended_at, s.end_reason = SessionState.ACTIVE.value, None, None
        db.commit()
        return s
    return None


def apply_retention(db: Session) -> int:
    now, removed = utcnow(), 0
    for org in db.scalars(select(Organisation)).all():
        cutoff = now - timedelta(days=org.retention_days)
        # Requests that never started have no end time; fall back to when they were created.
        reference = case((MonitoringSession.ended_at.is_not(None), MonitoringSession.ended_at),
                         else_=MonitoringSession.created_at)
        result = db.execute(delete(MonitoringSession).where(
            MonitoringSession.org_id == org.id, MonitoringSession.state != SessionState.ACTIVE, reference < cutoff))
        if result.rowcount:
            removed += result.rowcount
            db.add(AuditLog(org_id=org.id, actor_type="system", action="retention.purge",
                            detail={"sessions": result.rowcount, "older_than_days": org.retention_days}))
    db.execute(delete(AuditLog).where(AuditLog.at < now - timedelta(days=get_settings().audit_retention_days)))
    db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now))
    db.execute(delete(RateHit).where(RateHit.at < now - timedelta(hours=1)))
    db.commit()
    return removed
