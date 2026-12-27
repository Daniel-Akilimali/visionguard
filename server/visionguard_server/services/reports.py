"""CSV and PDF session reports."""
from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.graphics.charts.barcharts import HorizontalBarChart, VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..db import utcnow
from ..models import Event, MonitoringSession

TYPE_NAMES = {
    "FACE_DETECTED": "Face detected", "FACE_NOT_DETECTED": "Face not visible",
    "HEAD_TURN_LEFT": "Head turned left", "HEAD_TURN_RIGHT": "Head turned right",
    "HEAD_DOWN": "Head down", "HEAD_UP": "Head up", "LOOKING_AWAY": "Looking away",
    "MULTIPLE_FACES": "Multiple faces", "PHONE_DETECTED": "Phone visible", "CAMERA_DISCONNECTED": "Camera disconnected",
    "MONITORING_INTERRUPTED": "Monitoring interrupted",
}
SEVERITY_NAMES = {"green": "Normal", "yellow": "Notice", "red": "High priority"}
OUTCOME_NAMES = {"no_concern": "No concern", "follow_up": "Follow up", "inconclusive": "Inconclusive", None: ""}
DISCLAIMER = ("Observations in this report were generated automatically from camera images. Head direction and gaze are "
              "estimates affected by lighting, camera position, glasses and individual differences. They describe what was "
              "visible, not why, and are not evidence of dishonesty or wrongdoing. Only the section marked as human review "
              "contains conclusions made by people.")

NAVY, TEAL, AMBER, RED = (colors.HexColor(c) for c in ("#0e1b2e", "#0f7f8f", "#c98200", "#c93636"))
GRID, SOFT, MUTED = (colors.HexColor(c) for c in ("#cfd8e3", "#f2f6fa", "#54657a"))


def duration(seconds: float) -> str:
    s = int(round(seconds))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s" if m else f"{s}s"


def safe_cell(value) -> str:
    """Stops spreadsheet programs from executing user-supplied text as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


CSV_HEADER = ["event_id", "session_id", "session_title", "subject", "device", "category", "type", "severity",
              "started_at_utc", "ended_at_utc", "duration_s", "occurrences", "signal_confidence",
              "human_review_status", "human_outcome", "reviewed_at_utc", "human_notes"]


def events_csv(events: list[Event]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    iso = lambda t: t.isoformat(timespec="milliseconds") if t else ""
    for e in events:
        w.writerow([e.id, e.session_id, safe_cell(e.session.title), safe_cell(e.session.subject_label),
                    safe_cell(e.session.device.name), e.category, e.type, e.severity, iso(e.started_at), iso(e.ended_at),
                    e.duration_s, e.occurrences, "" if e.confidence is None else e.confidence, e.review_status,
                    e.review_outcome or "", iso(e.reviewed_at),
                    safe_cell(" | ".join(f"{n.author_name}: {n.body}" for n in e.notes))])
    return "\ufeff" + buf.getvalue()  # BOM: Excel otherwise misreads non-ASCII text


def _styles():
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["Normal"], fontSize=9, leading=12.5)
    return {"title": ParagraphStyle("t", parent=body, fontName="Helvetica-Bold", fontSize=18, leading=23, textColor=NAVY),
            "h2": ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=12, leading=16, spaceBefore=12,
                                 spaceAfter=5, textColor=NAVY),
            "body": body, "small": ParagraphStyle("s", parent=body, fontSize=8, leading=10.5),
            "muted": ParagraphStyle("m", parent=body, fontSize=8, leading=11, textColor=MUTED)}


def _table(rows, widths, header=True, extra=()):
    style = [("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.4, GRID), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LEFTPADDING", (0, 0), (-1, -1), 4)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                  ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    return Table(rows, widths, repeatRows=1 if header else 0, style=TableStyle([*style, *extra]))


def _breakdown_chart(breakdown) -> Drawing:
    rows = list(reversed(breakdown))
    h = 24 + 17 * len(rows)
    d = Drawing(170 * mm, h)
    c = HorizontalBarChart()
    c.x, c.y, c.width, c.height = 115, 14, 340, h - 18
    c.data = [[r["count"] for r in rows]]
    c.categoryAxis.categoryNames = [TYPE_NAMES[r["type"]] for r in rows]
    c.categoryAxis.labels.fontSize = c.valueAxis.labels.fontSize = c.barLabels.fontSize = 8
    c.bars[0].fillColor, c.bars[0].strokeColor = TEAL, None
    c.barLabelFormat, c.barLabels.nudge = "%d", 8
    c.valueAxis.valueMin, c.valueAxis.valueStep = 0, max(1, -(-max(r["count"] for r in rows) // 6))
    d.add(c)
    return d


def _timeline_chart(timeline) -> Drawing:
    d = Drawing(170 * mm, 120)
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 26, 24, 440, 80
    c.data = [[b["yellow"] for b in timeline], [b["red"] for b in timeline]]
    c.categoryAxis.style = "stacked"
    c.categoryAxis.categoryNames = [duration(b["offset_s"]).replace(" 00s", "") if i % 4 == 0 else ""
                                    for i, b in enumerate(timeline)]
    c.categoryAxis.labels.fontSize = c.valueAxis.labels.fontSize = 7
    c.bars[0].fillColor, c.bars[1].fillColor = AMBER, RED
    c.bars.strokeColor = None
    peak = max(b["yellow"] + b["red"] for b in timeline)
    c.valueAxis.valueMin, c.valueAxis.valueMax, c.valueAxis.valueStep = 0, max(peak, 1), max(1, -(-peak // 4))
    d.add(c)
    d.add(String(26, 111, "Notice", fontSize=8, fillColor=AMBER))
    d.add(String(60, 111, "High priority", fontSize=8, fillColor=RED))
    return d


def session_pdf(s: MonitoringSession, report: dict, org_name: str, tz: ZoneInfo, generated_by: str) -> bytes:
    st = _styles()
    P = lambda text, style="small": Paragraph(escape(str(text)).replace("\n", "<br/>"), st[style])
    when = lambda t: t.astimezone(tz).strftime("%d %b %Y, %H:%M:%S") if t else "-"
    clock = lambda t: t.astimezone(tz).strftime("%H:%M:%S")
    observed = [e for e in report["events"] if e.severity != "green"]

    story = [P(s.title or "Monitoring session report", "title"),
             P(f"{org_name}. Generated {when(utcnow())} ({tz.key}) by {generated_by}.", "muted"), Spacer(1, 8),
             Table([[P(DISCLAIMER)]], [174 * mm], style=TableStyle([
                 ("BACKGROUND", (0, 0), (-1, -1), SOFT), ("BOX", (0, 0), (-1, -1), 0.5, GRID),
                 ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))]

    facts = [("Person or reference", s.subject_label or "Not given"), ("Device", f"{s.device.name} ({s.device.platform or 'unknown system'})"),
             ("Camera", f"{s.camera_name or 'Unknown'} {s.camera_resolution or ''}"), ("Profile", s.profile_name),
             ("Consent recorded", when(s.consent_at)), ("Started", when(s.started_at)), ("Ended", when(s.ended_at)),
             ("Monitored time", duration(report["seconds"])),
             ("Status", s.state.replace("_", " ") + (f" ({s.end_reason.replace('_', ' ')})" if s.end_reason else ""))]
    story += [P("Session", "h2"), _table([[P(k), P(v)] for k, v in facts], [42 * mm, 132 * mm], header=False)]

    rate = f"{report['per_hour']} per hour" if report["per_hour"] is not None else "session too short for a rate"
    story += [P("Automated observations", "h2"),
              P(f"{report['observed']} observations: {report['warning']} notices and {report['high']} high priority ({rate}).", "body")]
    if observed:
        story += [Spacer(1, 6), _table(
            [["Observation", "Events", "Episodes", "Total time", "Longest", "High priority"]] +
            [[TYPE_NAMES[b["type"]], b["count"], b["occurrences"], duration(b["total_s"]), duration(b["longest_s"]), b["high"]]
             for b in report["breakdown"]], [54 * mm, 22 * mm, 22 * mm, 28 * mm, 24 * mm, 24 * mm]),
            KeepTogether([P("Frequency by type", "h2"), _breakdown_chart(report["breakdown"])])]
        if report["timeline"]:
            story.append(KeepTogether([P("Distribution over the session", "h2"), _timeline_chart(report["timeline"])]))
        story += [P("Event log", "h2"), _table(
            [["Start", "End", "Duration", "Observation", "Severity", "Signal", "Review"]] +
            [[clock(e.started_at), clock(e.ended_at) if e.ended_at else "open", f"{e.duration_s:.1f} s", TYPE_NAMES[e.type],
              SEVERITY_NAMES[e.severity], "-" if e.confidence is None else f"{e.confidence:.0%}", e.review_status.capitalize()]
             for e in observed], [22 * mm, 22 * mm, 22 * mm, 42 * mm, 24 * mm, 18 * mm, 24 * mm],
            extra=[("TEXTCOLOR", (4, i), (4, i), RED if e.severity == "red" else AMBER) for i, e in enumerate(observed, 1)]),
            Spacer(1, 3), P("Signal: share of analysed frames supporting the observation, scaled by image quality. "
                            "It is not a probability that the observation is correct.", "muted")]

    comparison = report["comparison"]
    if len(comparison["sessions"]) > 1:
        basis = "the same person or reference" if comparison["basis"] == "subject" else "the same device"
        story.append(KeepTogether([P("Comparison with earlier sessions", "h2"), P(f"Earlier sessions with {basis}.", "muted"), Spacer(1, 4),
            _table([["Session", "Started", "Monitored", "Observations", "Per hour"]] +
                   [[P((r["title"] or "Untitled") + (" (this session)" if r["current"] else "")), when(r["started_at"]),
                     duration(r["seconds"]), r["observed"], "-" if r["per_hour"] is None else r["per_hour"]]
                    for r in comparison["sessions"]], [62 * mm, 44 * mm, 26 * mm, 24 * mm, 18 * mm])]))

    story += [P("Human review", "h2")]
    reviewed = [e for e in report["events"] if e.review_status == "reviewed" or e.notes]
    outcomes = Counter(OUTCOME_NAMES[e.review_outcome] for e in reviewed if e.review_outcome)
    line = f"{report['reviewed']} of {report['observed']} observations reviewed."
    if outcomes:
        line += " Outcomes: " + ", ".join(f"{k.lower()} {v}" for k, v in outcomes.items()) + "."
    story.append(P(line, "body"))
    if reviewed:
        story += [Spacer(1, 5), _table(
            [["Event", "Outcome", "Reviewer notes"]] +
            [[P(f"{clock(e.started_at)} {TYPE_NAMES[e.type]}"), OUTCOME_NAMES[e.review_outcome] or "-",
              P("\n".join(f"{n.author_name}, {when(n.created_at)}: {n.body}" for n in e.notes) or "-")] for e in reviewed],
            [52 * mm, 26 * mm, 96 * mm])]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, f"Session {s.id}")
        canvas.drawRightString(192 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=s.title or "Monitoring session report", author=org_name).build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
