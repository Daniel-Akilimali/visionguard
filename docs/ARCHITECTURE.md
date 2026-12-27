# Architecture

```mermaid
flowchart LR
  subgraph PC[Monitored computer]
    Cam[Webcam] --> Cap[Capture thread]
    Cap --> An[Analyzer: landmarks, head pose, gaze, presence, other faces]
    Cap --> Ph[Phone detector, own thread]
    Ph --> En
    An --> En[Event engine]
    En --> DB[(SQLite: events + outbox)]
    An --> Pv[Loopback preview 127.0.0.1:8765]
    DB --> CC[Cloud client]
  end
  subgraph Cloud
    API[FastAPI: REST + WebSocket] --- PG[(PostgreSQL)]
    Web[Caddy: dashboard + TLS] --> API
  end
  CC -- "outbound WSS: events, status, outline points" --> Web
  Br[Dashboard browser] -- HTTPS / WSS --> Web
  Br -. "video, same computer only" .-> Pv
```

## Agent

| Module | Responsibility |
|---|---|
| `camera/` | Device names and selection; newest-frame capture thread; reconnects after unplugging or a stuck driver |
| `vision/landmarks.py` | MediaPipe Face Landmarker: a single-face tracker for the person. A YuNet scan twice a second counts faces, including distant ones |
| `vision/phone.py` | D-FINE-S object detector on its own thread. Alternates between the whole picture and the area around the hands; a phone needs one clear look or two of three |
| `vision/head_pose.py`, `gaze.py`, `presence.py` | Pure functions and small state machines, each testable alone |
| `vision/analyzer.py` | Low-light correction, smoothing (One-Euro filter), neutral-pose calibration, hysteresis |
| `events/engine.py` | Observations to deduplicated events. No knowledge of camera, cloud or use case |
| `pipeline.py` | The processing loop and overlay rendering |
| `store.py` | Durable local state and the outbox |
| `cloud/client.py` | Pairing, tokens, WebSocket, delivery, reconnection |
| `controller.py` | Session lifecycle and consent |
| `local/` | Console UI and its loopback API |

**Event life cycle.** A behaviour must persist for the minimum duration before anything is recorded. Gaps shorter than
the release time do not end it. If it recurs within the cooldown, the same event is reopened and its episode count rises.
Merging stops 60 s after the event began, so a long pattern still yields several events. Severity can rise once.
Notifications are sent only when an event opens or becomes high priority.

**Signal strength** is the share of analysed frames that supported the event multiplied by image quality (lighting, face
size). MediaPipe does not expose a calibrated probability, so the product does not pretend to have one.

## Protocol

The agent only makes outbound connections. Durable records (sessions, events) always carry their full state and a
revision number. The outbox keeps one row per entity, updated in place, so a session always precedes its events and the
queue stays small during long outages. The server applies a record only if its revision is newer, then acknowledges it.
Replays are harmless. Machine updates never touch the human review columns.

`welcome` tells a reconnecting agent about waiting requests, sessions to stop and the current default profile. Telemetry is
sent only while someone watches, five times a second, and is never stored.

## Security model

| Threat | Measure |
|---|---|
| Stolen passwords, guessing | Argon2id; constant-time failure path; limits per account and address |
| Stolen browser tokens | 15-minute access token in memory; rotating HttpOnly SameSite=Strict refresh cookie; reuse revokes the family |
| Cross-organisation access | Every lookup is scoped to the caller's organisation; foreign ids return 404; covered by tests |
| Rogue devices | One-use 10-minute pairing code; 256-bit device secret in the OS credential vault, hashed on the server; 10-minute device tokens; immediate revocation |
| Other websites reading the local camera | Loopback bind, Host allow-list (DNS rebinding), Origin check, random console key, strict cookie |
| Dashboard preview abuse | One-minute random grant per view; the agent stores only its hash; accepted only during a consented session |
| Interception | HTTPS required for any non-local server; HSTS |
| Script injection, CSV formulas | React escaping, strict CSP, formula-prefix neutralisation |
| Hidden monitoring | The server cannot turn the camera on. Consent happens at the device and is time-stamped; the console shows a live indicator |

Not covered: someone with administrator rights on the monitored computer can tamper with the agent. Treat its data as
observations, not as tamper-proof evidence.

## Decisions worth knowing

- **Preview in the dashboard.** The brief asks for a live webcam view in the dashboard and also forbids sending raw footage
  to the cloud. The dashboard therefore loads video directly from the agent's loopback address, which works only on the
  monitored computer. Elsewhere it draws the face from landmark points.
- **"Cheating alert" wording** from the reference video was replaced with neutral observations, as the brief requires.
- **Local console in a browser window** instead of a native toolkit: one UI technology, a small package, no GPU needs.
- **Synchronous SQLAlchemy** on worker threads: simpler and safe with both SQLite and PostgreSQL at this scale.

## Scaling

By default live connections and rate limits live in process memory, so the API runs as **one process**. That suits many
devices, and it is what Docker Compose does.

With `VG_CLUSTER=true` (PostgreSQL only) several instances can run:

- `realtime/bus.py` carries live messages between instances with PostgreSQL `LISTEN/NOTIFY`, compressed and split where
  needed. Commands wait for the instance holding the device to confirm delivery.
- Each device's current connection is stored on its row and renewed by heartbeats. The newest connection wins.
- Rate limits are counted in the database.
- `VG_SOCKET_MAX_S` closes connections in an orderly way before a host with a time limit cuts them. Clients reconnect at once.

The database stays the only source of truth. After a gap in the bus, an instance closes its connections so that every
client reconnects and fetches the current state.
