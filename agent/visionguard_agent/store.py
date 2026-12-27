"""Local durable state (SQLite): settings, sessions, events and the cloud outbox."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from visionguard_shared import EventRecord, SessionRecord, SessionState

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, sync INTEGER NOT NULL, last_seen TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, started_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_events_session ON events (session_id, started_at);
CREATE TABLE IF NOT EXISTS outbox (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, entity_id TEXT NOT NULL,
  revision INTEGER NOT NULL, payload TEXT NOT NULL, UNIQUE (kind, entity_id));
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalStore:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # settings
    def get(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO kv VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (key, json.dumps(value)))

    # sessions and events
    def save_session(self, record: SessionRecord, sync: bool) -> None:
        payload = record.model_dump_json()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO sessions VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "state=excluded.state, last_seen=excluded.last_seen, payload=excluded.payload",
                (record.id, record.state, int(sync), _now(), payload))
            if sync:
                self._enqueue("session", record.id, record.revision, payload)

    def save_event(self, record: EventRecord, sync: bool) -> None:
        payload = record.model_dump_json()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO events VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (record.id, record.session_id, record.started_at.isoformat(), payload))
            if sync:
                self._enqueue("event", record.id, record.revision, payload)

    def _enqueue(self, kind: str, entity_id: str, revision: int, payload: str) -> None:
        # Updating in place keeps the original position (a session always precedes its events) and
        # bounds the queue to one row per entity however long the network is down.
        self._db.execute(
            "INSERT INTO outbox (kind, entity_id, revision, payload) VALUES (?,?,?,?) "
            "ON CONFLICT(kind, entity_id) DO UPDATE SET revision=excluded.revision, payload=excluded.payload",
            (kind, entity_id, revision, payload))

    def touch_session(self, session_id: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE sessions SET last_seen=? WHERE id=?", (_now(), session_id))

    def unfinished_sessions(self) -> list[tuple[SessionRecord, bool, datetime]]:
        with self._lock:
            rows = self._db.execute("SELECT payload, sync, last_seen FROM sessions WHERE state=?",
                                    (SessionState.ACTIVE,)).fetchall()
        return [(SessionRecord.model_validate_json(p), bool(s), datetime.fromisoformat(t)) for p, s, t in rows]

    def session_events(self, session_id: str, limit: int = 200) -> list[EventRecord]:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM events WHERE session_id=? ORDER BY started_at DESC LIMIT ?",
                (session_id, limit)).fetchall()
        return [EventRecord.model_validate_json(r[0]) for r in rows]

    def purge_finished(self, older_than_days: int = 30) -> int:
        """Drop old local history that has already reached the cloud (or never needed to)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()
        with self._lock, self._db:
            ids = [r[0] for r in self._db.execute(
                "SELECT id FROM sessions WHERE state<>? AND last_seen<? AND id NOT IN "
                "(SELECT json_extract(payload,'$.session_id') FROM outbox WHERE kind='event') AND id NOT IN "
                "(SELECT entity_id FROM outbox WHERE kind='session')", (SessionState.ACTIVE, cutoff))]
            for sid in ids:
                self._db.execute("DELETE FROM events WHERE session_id=?", (sid,))
                self._db.execute("DELETE FROM sessions WHERE id=?", (sid,))
        return len(ids)

    # outbox
    def pending(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, kind, revision, payload FROM outbox ORDER BY seq LIMIT ?", (limit,)).fetchall()
        return [{"seq": s, "kind": k, "revision": r, "payload": json.loads(p)} for s, k, r, p in rows]

    def acknowledge(self, items: list[tuple[int, int]]) -> None:
        """Remove delivered rows, unless the entity changed again while the copy was in flight."""
        with self._lock, self._db:
            self._db.executemany("DELETE FROM outbox WHERE seq=? AND revision<=?", items)

    def outbox_size(self) -> int:
        with self._lock:
            return self._db.execute("SELECT count(*) FROM outbox").fetchone()[0]

    def clear_outbox(self) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM outbox")
