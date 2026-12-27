"""Aggregations for the dashboard and reports."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from visionguard_shared import SessionState

from ..db import utcnow
from ..models import Device, Event, MonitoringSession
from ..realtime.hub import hub


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def monitored_seconds(s: MonitoringSession, now: datetime | None = None) -> float:
    if not s.started_at:
        return 0.0
    end = s.ended_at or (now or utcnow())
    return max(0.0, (end - s.started_at).total_seconds())


def summary(db: Session, org_id: str) -> dict:
    states = dict(db.execute(select(MonitoringSession.state, func.count())
                             .where(MonitoringSession.org_id == org_id, MonitoringSession.started_at.is_not(None))
                             .group_by(MonitoringSession.state)).all())
    severities = dict(db.execute(select(Event.severity, func.count()).where(Event.org_id == org_id)
                                 .group_by(Event.severity)).all())
    devices = db.scalars(select(Device.id).where(Device.org_id == org_id, Device.revoked.is_(False))).all()
    unreviewed = db.scalar(select(func.count()).select_from(Event).where(
        Event.org_id == org_id, Event.review_status == "unreviewed", Event.severity != "green"))
    return {
        "sessions_total": sum(states.values()), "sessions_active": states.get(SessionState.ACTIVE, 0),
        "devices_total": len(devices), "devices_online": sum(hub.online(d) for d in devices),
        "events_total": sum(severities.values()), "events_warning": severities.get("yellow", 0),
        "events_high": severities.get("red", 0), "events_unreviewed": unreviewed,
    }


def _window(db: Session, org_id: str, start: datetime, end: datetime):
    sessions = db.scalars(select(MonitoringSession).where(
        MonitoringSession.org_id == org_id, MonitoringSession.started_at >= start, MonitoringSession.started_at < end)).all()
    events = db.execute(select(Event.started_at, Event.severity, Event.type, Event.duration_s).where(
        Event.org_id == org_id, Event.started_at >= start, Event.started_at < end)).all()
    return sessions, events


def _totals(sessions, events) -> dict:
    hours = sum(monitored_seconds(s) for s in sessions) / 3600
    observed = [e for e in events if e.severity != "green"]
    return {"sessions": len(sessions), "hours": round(hours, 2), "observations": len(observed),
            "high": sum(e.severity == "red" for e in observed),
            "per_hour": round(len(observed) / hours, 1) if hours >= 0.05 else None}


def trends(db: Session, org_id: str, days: int, tz: str) -> dict:
    z, now = zone(tz), utcnow()
    today = now.astimezone(z).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)
    sessions, events = _window(db, org_id, start, now)
    before = _window(db, org_id, start - timedelta(days=days), start)
    daily = {(start + timedelta(days=i)).date().isoformat(): {"yellow": 0, "red": 0, "sessions": 0} for i in range(days)}
    types: Counter = Counter()
    for e in events:
        if e.severity == "green":
            continue
        day = e.started_at.astimezone(z).date().isoformat()
        if day in daily:
            daily[day][e.severity] += 1
        types[e.type] += 1
    for s in sessions:
        day = s.started_at.astimezone(z).date().isoformat()
        if day in daily:
            daily[day]["sessions"] += 1
    return {"days": days, "daily": [{"date": d, **v} for d, v in daily.items()],
            "types": [{"type": t, "count": n} for t, n in types.most_common()],
            "current": _totals(sessions, events), "previous": _totals(*before)}


def session_report(db: Session, s: MonitoringSession) -> dict:
    events = db.scalars(select(Event).where(Event.session_id == s.id).order_by(Event.started_at)).all()
    observed = [e for e in events if e.severity != "green"]
    seconds = monitored_seconds(s)
    groups: dict[str, list[Event]] = defaultdict(list)
    for e in observed:
        groups[e.type].append(e)
    breakdown = [{"type": t, "category": g[0].category, "count": len(g), "occurrences": sum(e.occurrences for e in g),
                  "total_s": round(sum(e.duration_s for e in g), 1),
                  "longest_s": round(max(e.duration_s for e in g), 1),
                  "high": sum(e.severity == "red" for e in g)}
                 for t, g in sorted(groups.items(), key=lambda kv: -len(kv[1]))]
    bins = _timeline(s, observed, seconds)
    return {"seconds": round(seconds, 1), "events": events, "observed": len(observed),
            "warning": sum(e.severity == "yellow" for e in observed), "high": sum(e.severity == "red" for e in observed),
            "reviewed": sum(e.review_status == "reviewed" for e in observed),
            "per_hour": round(len(observed) / (seconds / 3600), 1) if seconds >= 180 else None,
            "breakdown": breakdown, "timeline": bins, "comparison": _comparison(db, s)}


def _timeline(s: MonitoringSession, events, seconds: float, slots: int = 24) -> list[dict]:
    if seconds <= 0:
        return []
    width = seconds / slots
    out = [{"offset_s": round(i * width, 1), "yellow": 0, "red": 0} for i in range(slots)]
    for e in events:
        i = int((e.started_at - s.started_at).total_seconds() / width)
        out[min(max(i, 0), slots - 1)][e.severity] += 1
    return out


def _comparison(db: Session, s: MonitoringSession) -> dict:
    """Against earlier sessions of the same person/reference when labelled, otherwise of the same device."""
    if not s.started_at:
        return {"basis": None, "sessions": []}
    q = select(MonitoringSession).where(MonitoringSession.org_id == s.org_id, MonitoringSession.id != s.id,
                                        MonitoringSession.started_at < s.started_at)
    if s.subject_label:
        basis, q = "subject", q.where(MonitoringSession.subject_label == s.subject_label)
    else:
        basis, q = "device", q.where(MonitoringSession.device_id == s.device_id)
    earlier = db.scalars(q.order_by(MonitoringSession.started_at.desc()).limit(9)).all()
    ids = [x.id for x in earlier] + [s.id]
    counts = dict(db.execute(select(Event.session_id, func.count()).where(
        Event.session_id.in_(ids), Event.severity != "green").group_by(Event.session_id)).all())
    rows = []
    for x in [*reversed(earlier), s]:
        sec = monitored_seconds(x)
        rows.append({"id": x.id, "title": x.title, "started_at": x.started_at, "seconds": round(sec, 1),
                     "observed": counts.get(x.id, 0), "current": x.id == s.id,
                     "per_hour": round(counts.get(x.id, 0) / (sec / 3600), 1) if sec >= 180 else None})
    rates = [r["per_hour"] for r in rows if not r["current"] and r["per_hour"] is not None]
    return {"basis": basis, "sessions": rows, "median_per_hour": round(median(rates), 1) if rates else None}
