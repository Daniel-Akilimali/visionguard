import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from visionguard_server.db import SessionLocal, utcnow
from visionguard_server.models import Device, MonitoringSession, PairingCode, Profile, RefreshToken
from visionguard_server.services import sessions as svc

NOW = datetime.now(timezone.utc).replace(microsecond=0)
iso = lambda t: t.isoformat()


def session_rec(sid, rev=1, state="active", start=NOW - timedelta(minutes=30), **kw):
    return {"id": sid, "revision": rev, "state": state, "title": "Algebra", "subject_label": "Seat 4", "consent_at": iso(start),
            "started_at": iso(start), "camera_name": "Cam", "camera_resolution": "640x480", **kw}


def event_rec(sid, eid=None, rev=1, type_="HEAD_TURN_LEFT", category="head_pose", severity="yellow", at=NOW - timedelta(minutes=20), **kw):
    return {"id": eid or str(uuid.uuid4()), "revision": rev, "session_id": sid, "category": category, "type": type_, "severity": severity,
            "started_at": iso(at), "duration_s": 2.0, "confidence": 0.9, "details": {"yaw": 31.5}, **kw}


def batch(*records):
    return {"type": "batch", "items": [{"seq": i, "kind": "event" if "session_id" in r else "session", "revision": r["revision"], "payload": r}
                                       for i, r in enumerate(records, 1)]}


@pytest.fixture
def recorded(admin):
    """One finished session with three events, uploaded through the device channel."""
    device, sid = admin.pair(), str(uuid.uuid4())
    with admin.agent(device) as ws:
        assert ws.receive_json()["type"] == "welcome"
        ws.send_json(batch(
            session_rec(sid), event_rec(sid, ended_at=iso(NOW - timedelta(minutes=19))),
            event_rec(sid, type_="MULTIPLE_FACES", category="multiple_faces", severity="red", at=NOW - timedelta(minutes=10)),
            event_rec(sid, type_="FACE_DETECTED", category="presence", severity="green", at=NOW - timedelta(minutes=29)),
            session_rec(sid, 2, "ended", ended_at=iso(NOW), end_reason="ended_by_participant")))
        ack = ws.receive_json()
        assert len(ack["items"]) == 5 and ack["rejected"] == []
    return device, sid


# -- authentication -----------------------------------------------------------
def test_login_refresh_rotation_and_theft_detection(http, admin):
    assert http.post("/api/auth/login", json={"email": "admin@example.com", "password": "wrong password"}).status_code == 401
    r = http.post("/api/auth/login", json={"email": "ADMIN@example.com", "password": "correct horse battery"})
    assert r.status_code == 200 and "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]
    stolen = http.cookies.get("vg_refresh")
    assert http.post("/api/auth/refresh").status_code == 200
    assert http.cookies.get("vg_refresh") != stolen
    with SessionLocal() as db:
        for t in db.query(RefreshToken).filter(RefreshToken.used_at.is_not(None)):
            t.used_at -= timedelta(minutes=5)
        db.commit()
    current = http.cookies.get("vg_refresh")
    http.cookies.clear()
    assert http.post("/api/auth/refresh", headers={"cookie": f"vg_refresh={stolen}"}).status_code == 401
    assert http.post("/api/auth/refresh", headers={"cookie": f"vg_refresh={current}"}).status_code == 401  # whole family revoked


def test_logout_and_password_change(http, admin):
    assert admin.post("/api/auth/password", {"current": "nope nope nope", "new": "another long one"}).status_code == 400
    assert admin.post("/api/auth/password", {"current": "correct horse battery", "new": "another long one"}).status_code == 200
    assert http.post("/api/auth/logout").status_code == 204
    assert http.post("/api/auth/refresh").status_code == 401


def test_login_is_rate_limited(http, admin):
    codes = [http.post("/api/auth/login", json={"email": "admin@example.com", "password": "bad bad bad"}).status_code for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[-1] == 429


def test_validation_errors_do_not_echo_passwords(http):
    r = http.post("/api/auth/register", json={"email": "x@example.com", "name": "x", "password": "short!", "organisation": "o"})
    assert r.status_code == 422 and "short!" not in r.text


def test_every_route_needs_authentication(http):
    public = {"/healthz", "/readyz", "/api/auth/options", "/api/auth/register", "/api/auth/login", "/api/auth/refresh", "/api/auth/logout",
              "/api/agent/pair", "/api/agent/token"}
    spec = http.get("/api/openapi.json").json()
    checked = 0
    for path, methods in spec["paths"].items():
        for method in methods:
            if path not in public:
                checked += 1
                assert http.request(method, path.replace("{", "").replace("}", "")).status_code == 401, (method, path)
    assert checked > 25


# -- roles and tenancy --------------------------------------------------------
def test_roles(admin, recorded):
    _, sid = recorded
    viewer, reviewer, operator = (admin.invite(f"{r}@example.com", r) for r in ("viewer", "reviewer", "operator"))
    eid = admin.get("/api/events").json()["items"][0]["id"]
    review = {"status": "reviewed", "outcome": "no_concern"}
    assert viewer.get("/api/events").status_code == 200
    assert viewer.call("PUT", f"/api/events/{eid}/review", json=review).status_code == 403
    assert viewer.get(f"/api/sessions/{sid}/report.pdf").status_code == 403
    assert operator.call("PUT", f"/api/events/{eid}/review", json=review).status_code == 403
    assert reviewer.call("PUT", f"/api/events/{eid}/review", json=review).status_code == 200
    assert reviewer.post("/api/devices/pairing-code").status_code == 403
    assert operator.post("/api/devices/pairing-code").status_code == 201
    for account in (viewer, reviewer, operator):
        assert account.get("/api/organisation/audit").status_code == 403
        assert account.post("/api/profiles", {"name": "x"}).status_code == 403


def test_last_admin_cannot_be_removed_and_deactivation_is_immediate(admin):
    assert admin.call("PATCH", f"/api/organisation/members/{admin.me['id']}", json={"role": "viewer"}).status_code == 409
    other = admin.invite("v@example.com", "viewer")
    assert admin.call("PATCH", f"/api/organisation/members/{other.me['id']}", json={"active": False}).status_code == 200
    assert other.get("/api/events").status_code == 401


def test_invitation_is_bound_to_email_and_single_use(http, admin):
    token = admin.post("/api/organisation/invitations", {"email": "a@example.com", "role": "viewer"}).json()["token"]
    body = {"name": "n", "password": "correct horse battery", "invitation": token}
    assert http.post("/api/auth/register", json=body | {"email": "b@example.com"}).status_code == 400
    assert http.post("/api/auth/register", json=body | {"email": "a@example.com"}).status_code == 201
    assert http.post("/api/auth/register", json=body | {"email": "a@example.com"}).status_code == 400


def test_organisations_are_isolated(admin, rival, recorded):
    device, sid = recorded
    eid = admin.get("/api/events").json()["items"][0]["id"]
    assert rival.get("/api/events").json()["total"] == 0 and rival.get("/api/sessions").json()["total"] == 0
    for method, path, body in [("GET", f"/api/events/{eid}", None), ("PUT", f"/api/events/{eid}/review", {"status": "reviewed"}),
                               ("POST", f"/api/events/{eid}/notes", {"body": "x"}), ("GET", f"/api/sessions/{sid}/report", None),
                               ("GET", f"/api/sessions/{sid}/report.pdf", None), ("DELETE", f"/api/devices/{device['device_id']}", None),
                               ("POST", "/api/sessions", {"device_id": device["device_id"]})]:
        assert rival.call(method, path, json=body).status_code == 404, path
    assert rival.post("/api/events/review", {"ids": [eid]}).json()["updated"] == 0
    d2 = rival.pair()
    with rival.agent(d2) as ws:  # another tenant's device cannot write into this session either
        ws.receive_json()
        ws.send_json(batch(session_rec(sid, 9, "active"), event_rec(sid), event_rec(sid, eid, 9)))
        ack = ws.receive_json()
        assert len(ack["rejected"]) == 3
    assert admin.get(f"/api/sessions/{sid}").json()["state"] == "ended"


# -- devices ------------------------------------------------------------------
def test_pairing_code_single_use_and_expiry(http, admin):
    code = admin.post("/api/devices/pairing-code").json()["code"]
    body = {"code": code.lower().replace("-", " "), "name": "PC"}
    assert http.post("/api/agent/pair", json=body).status_code == 200
    assert http.post("/api/agent/pair", json=body).status_code == 400
    code = admin.post("/api/devices/pairing-code").json()["code"]
    with SessionLocal() as db:
        db.query(PairingCode).update({"expires_at": utcnow() - timedelta(seconds=1)})
        db.commit()
    assert http.post("/api/agent/pair", json={"code": code, "name": "PC"}).status_code == 400
    codes = [http.post("/api/agent/pair", json={"code": "AAAA-AAAA", "name": "x"}).status_code for _ in range(10)]
    assert codes[-1] == 429


def test_revoked_device_loses_access(http, admin):
    d = admin.pair()
    assert admin.call("DELETE", f"/api/devices/{d['device_id']}").status_code == 204
    assert http.post("/api/agent/token", json={"device_id": d["device_id"], "device_secret": d["device_secret"]}).status_code == 401
    with pytest.raises(Exception):
        with admin.agent(d) as ws:  # even with an unexpired token
            ws.receive_json()


def test_dashboard_token_is_not_a_device_token(http, admin):
    with pytest.raises(Exception):
        with http.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {admin.token}"}) as ws:
            ws.receive_json()
    d = admin.pair()
    assert http.get("/api/events", headers={"Authorization": f"Bearer {d['token']}"}).status_code == 401


# -- ingest -------------------------------------------------------------------
def test_ingest_is_idempotent_and_keeps_reviews(admin):
    device, sid, eid = admin.pair(), str(uuid.uuid4()), str(uuid.uuid4())
    with admin.agent(device) as ws:
        ws.receive_json()
        for _ in range(2):  # duplicate delivery
            ws.send_json(batch(session_rec(sid), event_rec(sid, eid)))
            ws.receive_json()
        assert admin.get("/api/events").json()["total"] == 1
        admin.call("PUT", f"/api/events/{eid}/review", json={"status": "reviewed", "outcome": "follow_up"})
        ws.send_json(batch(event_rec(sid, eid, 3, severity="red", duration_s=9, ended_at=iso(NOW))))
        ws.receive_json()
        ws.send_json(batch(event_rec(sid, eid, 2, duration_s=5)))  # late, stale copy
        ws.receive_json()
    e = admin.get(f"/api/events/{eid}").json()
    assert (e["severity"], e["duration_s"], e["review_status"], e["review_outcome"]) == ("red", 9, "reviewed", "follow_up")


def test_bad_records_are_reported_without_blocking_good_ones(admin):
    device, sid = admin.pair(), str(uuid.uuid4())
    good = event_rec(sid)
    with admin.agent(device) as ws:
        ws.receive_json()
        ws.send_json(batch(session_rec(sid), event_rec(sid, category="gaze"), event_rec(str(uuid.uuid4())), event_rec(sid, duration_s=-1), good))
        ack = ws.receive_json()
        assert len(ack["items"]) == 5 and len(ack["rejected"]) == 3
    assert [e["id"] for e in admin.get("/api/events").json()["items"]] == [good["id"]]


# -- live -------------------------------------------------------------------
def test_request_consent_telemetry_and_stop(http, admin):
    device = admin.pair()
    assert admin.post("/api/sessions", {"device_id": device["device_id"]}).status_code == 409  # offline
    with admin.agent(device) as agent, http.websocket_connect("/ws/dashboard") as dash:
        agent.receive_json()
        dash.send_json({"type": "auth", "access_token": admin.token})
        assert dash.receive_json()["type"] == "ready"
        s = admin.post("/api/sessions", {"device_id": device["device_id"], "title": "Live"}).json()
        assert s["state"] == "awaiting_consent" and s["started_at"] is None
        req = agent.receive_json()
        assert req["type"] == "session.request" and req["organisation"] == "Acme" and req["record"]["id"] == s["id"]
        assert dash.receive_json()["session"]["state"] == "awaiting_consent"
        assert admin.post("/api/sessions", {"device_id": device["device_id"]}).status_code == 409  # one at a time
        agent.send_json(batch(session_rec(s["id"], 2, start=utcnow())))
        agent.receive_json()
        assert dash.receive_json()["session"]["state"] == "active"
        dash.send_json({"type": "watch", "session_id": s["id"]})
        agent.send_json({"type": "heartbeat", "data": {"session_id": s["id"], "fps": 12, "camera_connected": True}})
        assert agent.receive_json() == {"type": "telemetry", "enabled": True}
        agent.send_json({"type": "telemetry", "data": {"session_id": s["id"], "head": "left"}})
        assert dash.receive_json()["data"]["head"] == "left"
        agent.send_json(batch(event_rec(s["id"], at=utcnow())))
        agent.receive_json()
        m = dash.receive_json()
        assert (m["type"], m["change"], m["notify"]) == ("event", "opened", True)
        token = admin.post(f"/api/sessions/{s['id']}/preview").json()["token"]
        grant = agent.receive_json()
        assert grant["type"] == "preview.grant" and token not in str(grant)
        admin.post(f"/api/sessions/{s['id']}/stop")
        assert agent.receive_json() == {"type": "session.stop", "session_id": s["id"]}


def test_accept_racing_a_cancel_is_recorded_and_stopped(admin):
    device = admin.pair()
    with admin.agent(device) as agent:
        agent.receive_json()
        s = admin.post("/api/sessions", {"device_id": device["device_id"]}).json()
        agent.receive_json()
        assert admin.post(f"/api/sessions/{s['id']}/stop").json()["state"] == "cancelled"
        agent.receive_json()
        agent.send_json(batch(session_rec(s["id"], 2)))
        assert agent.receive_json()["type"] == "ack"
        assert agent.receive_json() == {"type": "session.stop", "session_id": s["id"]}


def test_dashboard_socket_rejects_bad_token_and_foreign_origin(http):
    for headers, first in (({}, {"type": "auth", "access_token": "x"}), ({"origin": "https://evil.example"}, None)):
        with pytest.raises(Exception):
            with http.websocket_connect("/ws/dashboard", headers=headers) as ws:
                if first:
                    ws.send_json(first)
                assert ws.receive_json()["type"] == "ready"


def test_vanished_device_marks_session_interrupted_until_it_reports_back(admin):
    device, sid = admin.pair(), str(uuid.uuid4())
    with admin.agent(device) as ws:
        ws.receive_json()
        ws.send_json(batch(session_rec(sid)))
        ws.receive_json()
    with SessionLocal() as db:
        db.query(Device).update({"last_seen_at": utcnow() - timedelta(hours=1)})
        db.commit()
        assert [s.id for s in svc.mark_interrupted(db, set())] == [sid]
        assert svc.resume_if_reported(db, sid, device["device_id"]).state == "active"


# -- search, reports, analytics -------------------------------------------------
def test_event_filters(admin, recorded):
    _, sid = recorded
    n = lambda **p: admin.get("/api/events", params=p).json()["total"]
    assert (n(), n(severity="red"), n(severity="observed"), n(category="head_pose"), n(session_id=sid)) == (3, 1, 2, 1, 3)
    assert (n(q="seat 4"), n(q="head turned"), n(q="100%"), n(q="desk")) == (3, 1, 0, 3)
    assert n(date_from=iso(NOW - timedelta(minutes=15))) == 1 and n(date_to=iso(NOW - timedelta(minutes=25))) == 1
    assert admin.get("/api/events", params={"date_from": "yesterday"}).status_code == 422


def test_notes_reports_and_csv_injection(admin, recorded):
    _, sid = recorded
    red = admin.get("/api/events", params={"severity": "red"}).json()["items"][0]["id"]
    assert admin.post(f"/api/events/{red}/notes", {"body": "=HYPERLINK(1) colleague <b>walked</b> past"}).status_code == 201
    d = admin.call("PUT", f"/api/events/{red}/review", json={"status": "reviewed", "outcome": "no_concern"}).json()
    assert d["reviewer_name"] == "admin" and d["notes"][0]["author_name"] == "admin"
    r = admin.get(f"/api/sessions/{sid}/report").json()
    assert (r["observed"], r["warning"], r["high"], r["reviewed"], r["seconds"], r["per_hour"]) == (2, 1, 1, 1, 1800, 4)
    pdf = admin.get(f"/api/sessions/{sid}/report.pdf", params={"tz": "Africa/Nairobi"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(pdf.content) > 3000
    rows = list(csv.DictReader(io.StringIO(admin.get(f"/api/sessions/{sid}/report.csv").content.decode("utf-8-sig"))))
    assert len(rows) == 3 and rows[-1]["human_outcome"] == "no_concern" and "walked" in rows[-1]["human_notes"]
    from visionguard_server.services.reports import safe_cell
    assert safe_cell("=1+1") == "'=1+1"


def test_analytics(admin, recorded):
    s = admin.get("/api/analytics/summary").json()
    assert (s["sessions_total"], s["sessions_active"], s["events_total"], s["events_warning"], s["events_high"], s["devices_total"]) == (1, 0, 3, 1, 1, 1)
    t = admin.get("/api/analytics/trends", params={"days": 7, "tz": "Africa/Nairobi"}).json()
    assert len(t["daily"]) == 7 and sum(d["yellow"] + d["red"] for d in t["daily"]) == 2 and t["previous"]["sessions"] == 0


def test_profiles(admin):
    first = admin.get("/api/profiles").json()[0]
    config = first["config"]
    config["rules"]["HEAD_DOWN"]["min_duration_s"] = 4
    p = admin.post("/api/profiles", {"name": "Exam", "config": config}).json()
    assert p["config"]["rules"]["HEAD_DOWN"]["min_duration_s"] == 4
    assert admin.call("DELETE", f"/api/profiles/{first['id']}").status_code == 409
    assert admin.post(f"/api/profiles/{p['id']}/default").json()["is_default"] is True
    assert [x["is_default"] for x in admin.get("/api/profiles").json()] == [True, False]
    config["sensitivity"] = 50
    assert admin.post("/api/profiles", {"name": "Bad", "config": config}).status_code == 422


def test_retention_removes_old_sessions_and_events(admin, recorded):
    _, sid = recorded
    assert admin.call("PATCH", "/api/organisation", json={"retention_days": 30}).status_code == 200
    with SessionLocal() as db:
        assert svc.apply_retention(db) == 0
        db.get(MonitoringSession, sid).ended_at = utcnow() - timedelta(days=31)
        db.commit()
        assert svc.apply_retention(db) == 1
    assert admin.get("/api/events").json()["total"] == 0


def test_audit_trail_and_security_headers(admin, recorded):
    actions = {a["action"] for a in admin.get("/api/organisation/audit").json()["items"]}
    assert {"user.register", "device.pairing_code", "device.paired", "session.active", "session.ended"} <= actions
    h = admin.get("/healthz").headers
    assert h["x-frame-options"] == "DENY" and "default-src 'self'" in h["content-security-policy"]


def test_production_refuses_unsafe_configuration():
    from visionguard_server.config import Settings
    with pytest.raises(ValueError):
        Settings(environment="production")
    with pytest.raises(ValueError):
        Settings(environment="production", secret_key="x" * 40, allowed_origins=["http://a.example"])
    assert Settings(environment="production", secret_key="x" * 40, allowed_origins=["https://a.example"]).production


def test_profiles_saved_before_phone_detection_gain_it_and_keep_their_values(admin):
    with SessionLocal() as db:
        p = db.query(Profile).first()
        config = {**p.config, "modules": {k: v for k, v in p.config["modules"].items() if k != "phone"},
                  "thresholds": {**{k: v for k, v in p.config["thresholds"].items() if k != "phone_confidence"}, "head_down_deg": 16},
                  "rules": {k: v for k, v in p.config["rules"].items() if k != "PHONE_DETECTED"}}
        p.config = config
        db.commit()
    c = admin.get("/api/profiles").json()[0]["config"]
    assert c["modules"]["phone"] and c["rules"]["PHONE_DETECTED"]["severity"] == "red" and c["thresholds"]["head_down_deg"] == 16
