"""Event search, review and export; dashboard analytics."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select

from ..db import utcnow
from ..deps import Db, Reader, audit, owned, require
from ..models import Device, Event, EventNote, MonitoringSession, User
from ..realtime.hub import hub
from ..schemas import BulkReviewIn, EventDetail, EventFilter, NoteIn, Page, ReviewIn
from ..services import analytics, reports
from ..services.sessions import event_out
from .sessions import _like

router = APIRouter(prefix="/api", tags=["events"])
Reviewer = require("events.review")
Filters = Annotated[EventFilter, Query()]
EXPORT_LIMIT = 50_000


def _query(user: User, f: EventFilter):
    q = select(Event).where(Event.org_id == user.org_id)
    for column in ("session_id", "category", "type", "review_status"):
        if value := getattr(f, column):
            q = q.where(getattr(Event, column) == value)
    if f.severity:
        q = q.where(Event.severity != "green") if f.severity == "observed" else q.where(Event.severity == f.severity)
    if f.date_from:
        q = q.where(Event.started_at >= f.date_from)
    if f.date_to:
        q = q.where(Event.started_at < f.date_to)
    if f.q and f.q.strip():
        like = _like(f.q)
        # "head turned" should also find HEAD_TURN_LEFT
        names = [t for t, label in reports.TYPE_NAMES.items() if f.q.strip().lower() in label.lower()]
        q = q.where(or_(
            Event.type.in_(names),
            Event.session_id.in_(select(MonitoringSession.id).join(Device).where(or_(
                MonitoringSession.title.ilike(like, escape="\\"), MonitoringSession.subject_label.ilike(like, escape="\\"),
                Device.name.ilike(like, escape="\\")))),
            Event.id.in_(select(EventNote.event_id).where(EventNote.body.ilike(like, escape="\\")))))
    return q


def _detail(db, e: Event) -> EventDetail:
    out = event_out(e, EventDetail)
    out.reviewer_name = e.reviewer.name if e.reviewer else None
    return out


def _changed(user: User, e: Event) -> None:
    hub.publish_threadsafe(user.org_id, {"type": "event", "change": "reviewed", "notify": False,
                                         "event": event_out(e).model_dump(mode="json")})


@router.get("/events", response_model=Page)
def list_events(user: Reader, db: Db, f: Filters, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=200)] = 50):
    q = _query(user, f)
    total = db.scalar(select(func.count()).select_from(q.with_only_columns(Event.id).subquery()))
    rows = db.scalars(q.order_by(Event.started_at.desc(), Event.id).offset((page - 1) * size).limit(size)).all()
    return Page(total=total, items=[event_out(e) for e in rows])


@router.get("/events.csv")
def export_events(request: Request, db: Db, f: Filters, user: User = require("reports.export")):
    q = _query(user, f)
    if db.scalar(select(func.count()).select_from(q.with_only_columns(Event.id).subquery())) > EXPORT_LIMIT:
        raise HTTPException(413, f"More than {EXPORT_LIMIT:,} events match. Narrow the filters, for example by date")
    rows = db.scalars(q.order_by(Event.started_at)).all()
    audit(db, "events.csv", user=user, request=request, rows=len(rows))
    db.commit()
    return Response(reports.events_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="events.csv"', "Cache-Control": "no-store"})


@router.post("/events/review")
def bulk_review(body: BulkReviewIn, request: Request, db: Db, user: User = Reviewer):
    rows = db.scalars(select(Event).where(Event.org_id == user.org_id, Event.id.in_(body.ids), Event.review_status == "unreviewed")).all()
    for e in rows:
        e.review_status, e.reviewed_by, e.reviewed_at = "reviewed", user.id, utcnow()
    audit(db, "event.review_bulk", user=user, request=request, count=len(rows))
    db.commit()
    for e in rows:
        _changed(user, e)
    return {"updated": len(rows)}


@router.get("/events/{event_id}", response_model=EventDetail)
def get_event(event_id: str, user: Reader, db: Db):
    return _detail(db, owned(db, Event, event_id, user))


@router.put("/events/{event_id}/review", response_model=EventDetail)
def review(event_id: str, body: ReviewIn, request: Request, db: Db, user: User = Reviewer):
    e = owned(db, Event, event_id, user)
    done = body.status == "reviewed"
    e.review_status, e.review_outcome = body.status, body.outcome if done else None
    e.reviewed_by, e.reviewed_at = (user.id, utcnow()) if done else (None, None)
    audit(db, "event.review", user=user, target=e.id, request=request, status=body.status, outcome=e.review_outcome)
    db.commit()
    db.refresh(e)
    _changed(user, e)
    return _detail(db, e)


@router.post("/events/{event_id}/notes", response_model=EventDetail, status_code=201)
def add_note(event_id: str, body: NoteIn, request: Request, db: Db, user: User = Reviewer):
    e = owned(db, Event, event_id, user)
    db.add(EventNote(event_id=e.id, author_id=user.id, author_name=user.name, body=body.body))
    audit(db, "event.note", user=user, target=e.id, request=request)
    db.commit()
    db.refresh(e)
    return _detail(db, e)


@router.get("/analytics/summary")
def summary(user: Reader, db: Db):
    return analytics.summary(db, user.org_id)


@router.get("/analytics/trends")
def trends(user: Reader, db: Db, days: Annotated[int, Query(ge=1, le=365)] = 14, tz: str = "UTC"):
    return analytics.trends(db, user.org_id, days, tz)
