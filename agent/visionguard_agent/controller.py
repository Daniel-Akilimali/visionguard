"""Application core: owns the camera, the monitoring session and the cloud link."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from visionguard_shared import EventType, MonitoringProfile, SessionRecord, SessionState, default_profile

from . import __version__
from .camera.capture import Camera
from .camera.devices import CameraDevice, list_cameras, resolve
from .cloud.client import CloudClient
from .credentials import CredentialVault
from .events.engine import EventUpdate, make_interruption
from .pipeline import MonitoringPipeline
from .store import LocalStore

log = logging.getLogger(__name__)


class ControllerError(Exception):
    """A user-correctable problem."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AgentController:
    def __init__(self, data_dir: Path, *, use_keyring: bool = True,
                 pipeline_factory: Callable[..., MonitoringPipeline] | None = None,
                 lister: Callable[[], list[CameraDevice]] = list_cameras, cloud_options: dict | None = None):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.store = LocalStore(data_dir / "agent.db")
        self._lister = lister
        self._pipeline_factory = pipeline_factory or (
            lambda dev, profile, cb: MonitoringPipeline(Camera(dev), profile, cb))
        self._lock = threading.RLock()
        self.pipeline: MonitoringPipeline | None = None
        self.session: SessionRecord | None = None
        self._session_sync = False
        self.request: dict | None = None        # cloud request waiting for local consent
        self._preview_grants: dict[str, float] = {}  # token hash -> expiry; lets the dashboard show the preview
        self._notifications: list[dict] = []
        self._notification_id = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self.cloud = CloudClient(self.store, CredentialVault(data_dir, use_keyring), self._on_command,
                                 self._telemetry, self._heartbeat, **(cloud_options or {}))
        self._recover()

    # -- start-up / shutdown ------------------------------------------------
    def _recover(self) -> None:
        """Close whatever a crash or power loss left open, and say so in the record."""
        for session, sync, last_seen in self.store.unfinished_sessions():
            now = _now()
            for ev in self.store.session_events(session.id, 10_000):
                if ev.ended_at is None:
                    end = max(ev.started_at, last_seen)
                    self.store.save_event(ev.model_copy(update={"ended_at": end, "revision": ev.revision + 1}), sync)
            rule = session.profile.rules[EventType.MONITORING_INTERRUPTED]
            if rule.enabled:
                self.store.save_event(make_interruption(
                    session.id, rule.severity, last_seen, now, "agent_restarted"), sync)
            self.store.save_session(session.model_copy(update={
                "state": SessionState.INTERRUPTED, "ended_at": last_seen, "end_reason": "agent_stopped_unexpectedly",
                "revision": session.revision + 1}), sync)
            log.warning("recovered interrupted session %s", session.id)
        self.store.purge_finished()

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        await asyncio.gather(self.cloud.run(), self._keepalive())

    async def _keepalive(self) -> None:
        while True:
            await asyncio.sleep(2)
            if self.session:
                self.store.touch_session(self.session.id)

    def shutdown(self) -> None:
        with self._lock:
            if self.session:
                self.stop_session("agent_closed")
            self.stop_preview()

    # -- camera -------------------------------------------------------------
    def cameras(self) -> list[CameraDevice]:
        return self._lister()

    def selected_camera(self, cameras: list[CameraDevice]) -> CameraDevice | None:
        saved = self.store.get("camera") or {}
        found = resolve(cameras, saved.get("index"), saved.get("name"))
        return found or (cameras[0] if cameras else None)

    def select_camera(self, index: int) -> None:
        device = next((c for c in self.cameras() if c.index == index), None)
        if device is None:
            raise ControllerError("That camera is no longer connected")
        with self._lock:
            if self.session:
                raise ControllerError("End the monitoring session before switching camera")
            self.store.set("camera", device.as_dict())
            if self.pipeline:
                self.stop_preview()
                self.start_preview()

    def start_preview(self) -> None:
        with self._lock:
            if self.pipeline:
                return
            device = self.selected_camera(self.cameras())
            if device is None:
                raise ControllerError("No camera was found. Connect a webcam and try again")
            self.pipeline = self._pipeline_factory(device, self.active_profile()[2], self._on_events)
            self.pipeline.start()

    def stop_preview(self) -> None:
        with self._lock:
            if self.session:
                raise ControllerError("The camera stays on while a session is running")
            pipeline, self.pipeline = self.pipeline, None
        if pipeline:
            pipeline.stop()

    # -- sessions -----------------------------------------------------------
    def active_profile(self) -> tuple[str | None, str, MonitoringProfile]:
        cached = self.store.get("cloud_profile")
        if cached:
            return cached["id"], cached["name"], MonitoringProfile.model_validate(cached["config"])
        return None, "Default", default_profile()

    def start_session(self, *, consent: bool, title: str = "", subject_label: str = "") -> SessionRecord:
        if not consent:
            raise ControllerError("Monitoring needs the consent of the person in front of the camera")
        with self._lock:
            if self.session:
                raise ControllerError("A session is already running")
            if self.request:
                raise ControllerError("Answer the waiting monitoring request first")
            pid, pname, profile = self.active_profile()
            return self._begin(SessionRecord(
                id=str(uuid.uuid4()), revision=1, state=SessionState.ACTIVE, origin="local", title=title,
                subject_label=subject_label, profile_id=pid, profile_name=pname, profile=profile))

    def _begin(self, record: SessionRecord) -> SessionRecord:
        self.start_preview()
        now = _now()
        self.session = record.model_copy(update={
            "state": SessionState.ACTIVE, "revision": record.revision + 1, "consent_at": now, "started_at": now,
            "camera_name": self.pipeline.camera.device.name, "camera_resolution": self.pipeline.camera.resolution})
        # Sessions run without a cloud link stay on this computer, even if it is paired later.
        self._session_sync = self.cloud.link is not None
        self._save_session()
        self.pipeline.begin_session(self.session.id, self.session.profile)
        return self.session

    def answer_request(self, accept: bool) -> None:
        with self._lock:
            if not self.request:
                raise ControllerError("There is no request to answer")
            record: SessionRecord = self.request["record"]
            if accept:
                self._begin(record)  # may raise (no camera): the request then stays open
                self.request = None
                return
            self.request = None
            self.store.save_session(record.model_copy(update={"revision": record.revision + 1,
                "state": SessionState.DECLINED, "ended_at": _now(), "end_reason": "consent_declined"}), True)
        self._wake_cloud()

    def stop_session(self, reason: str) -> None:
        with self._lock:
            if not self.session:
                return
            self.pipeline.end_session()  # flushes open events into the store first
            self.session = self.session.model_copy(update={
                "state": SessionState.ENDED, "ended_at": _now(), "end_reason": reason,
                "revision": self.session.revision + 1,
                "camera_resolution": self.pipeline.camera.resolution})
            self._save_session()
            self.session = None
            self._preview_grants.clear()
        self.stop_preview()

    def _save_session(self) -> None:
        self.store.save_session(self.session, self._session_sync)
        self._wake_cloud()

    # -- events (called from the pipeline thread) ---------------------------
    def _on_events(self, updates: list[EventUpdate]) -> None:
        for u in updates:
            self.store.save_event(u.event, self._session_sync)
            if u.notify:
                self._notification_id += 1
                self._notifications.append({"id": self._notification_id, "change": u.change,
                                            "event": u.event.model_dump(mode="json")})
        del self._notifications[:-20]
        self._wake_cloud()

    def _wake_cloud(self) -> None:
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self.cloud.notify_outbox)

    # -- cloud --------------------------------------------------------------
    async def _on_command(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "welcome":
            self.store.set("cloud_profile", msg.get("default_profile"))
            wanted = {s["record"]["id"] for s in msg.get("requests", [])}
            with self._lock:
                if self.request and self.request["record"].id not in wanted:
                    self.request = None  # cancelled while we were offline
            for req in msg.get("requests", []):
                self._receive_request(req)
            for sid in msg.get("stop", []):
                await self._stop_from_cloud(sid)
        elif kind == "profile":
            self.store.set("cloud_profile", msg.get("default_profile"))
        elif kind == "session.request":
            self._receive_request(msg)
        elif kind == "preview.grant":
            if self.session and self.session.id == msg["session_id"]:
                now = time.monotonic()
                self._preview_grants = {h: t for h, t in self._preview_grants.items() if t > now}
                self._preview_grants[msg["token_hash"]] = now + min(float(msg["expires_in"]), 300)
        elif kind == "session.stop":
            await self._stop_from_cloud(msg["session_id"])

    def _receive_request(self, msg: dict) -> None:
        record = SessionRecord.model_validate(msg["record"])
        with self._lock:
            if self.session and self.session.id == record.id:
                return
            self.request = {"record": record, "requested_by": msg.get("requested_by", ""),
                            "organisation": msg.get("organisation", "")}

    async def _stop_from_cloud(self, session_id: str) -> None:
        with self._lock:
            if self.request and self.request["record"].id == session_id:
                self.request = None
                return
            running = self.session and self.session.id == session_id
        if running:
            await asyncio.to_thread(self.stop_session, "ended_by_operator")

    def preview_allowed(self, token: str | None) -> bool:
        if not token or not self.session:
            return False
        digest = hashlib.sha256(token.encode()).hexdigest()
        return self._preview_grants.get(digest, 0) > time.monotonic()

    def _telemetry(self) -> dict | None:
        pipeline, session = self.pipeline, self.session
        if not (pipeline and session):
            return None
        return pipeline.telemetry() | {"session_id": session.id}

    def _heartbeat(self) -> dict:
        p = self.pipeline
        t = p.telemetry() if p else None
        return {"agent_version": __version__, "session_id": self.session.id if self.session else None,
                "camera_connected": t["camera"]["connected"] if t else None,
                "fps": t["fps"] if t else None, "outbox": self.store.outbox_size()}

    # -- local UI -----------------------------------------------------------
    def state(self) -> dict:
        with self._lock:
            session, request, pipeline = self.session, self.request, self.pipeline
        _, profile_name, _ = self.active_profile()
        return {
            "version": __version__, "profile_name": profile_name,
            "session": session.model_dump(mode="json", exclude={"profile"}) if session else None,
            "synced": self._session_sync,
            "request": {"organisation": request["organisation"], "requested_by": request["requested_by"],
                        "title": request["record"].title, "subject_label": request["record"].subject_label,
                        "profile_name": request["record"].profile_name,
                        "modules": request["record"].profile.modules.model_dump(),
                        "share_landmarks": request["record"].profile.share_landmarks} if request else None,
            "live": pipeline.telemetry() if pipeline else None,
            "cloud": {"status": self.cloud.status, "error": self.cloud.last_error, "outbox": self.store.outbox_size(),
                      **(self.cloud.link or {})},
            "notifications": list(self._notifications),
        }
