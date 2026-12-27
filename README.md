# VisionGuard

AI-assisted visual monitoring for one person at one webcam. A Python agent analyses the camera **on the monitored
computer** and sends structured observations to a cloud dashboard, where people review them.

VisionGuard reports what was visible: a head turned, no face in view, two faces. It does not decide whether anyone
cheated, does not identify people, and does not estimate emotions. Video is never recorded or uploaded.

| Folder | What it is |
|---|---|
| `agent/` | Local agent: camera, MediaPipe face landmarks, head pose, gaze, event engine, offline queue, local console |
| `server/` | Cloud backend: FastAPI, SQLAlchemy, Alembic, WebSockets, PDF and CSV reports |
| `web/` | Dashboard: React, TypeScript, Vite, Tailwind, Recharts |
| `shared/` | The contract both sides validate against: events, profiles, protocol |
| `tests/` | End-to-end tests: real agent against a real server |
| `deploy/`, `docker-compose.yml` | Production stack: PostgreSQL, API, Caddy with automatic HTTPS |

## Try it on one Windows computer

Requires Python 3.11 to 3.13 and Node.js 22 or later.

```powershell
.\scripts\setup.ps1        # once
.\scripts\run-cloud.ps1    # window 1: http://127.0.0.1:8000
.\scripts\run-agent.ps1    # window 2: opens the agent console
```

1. Open http://127.0.0.1:8000 and create your organisation.
2. Go to **Devices**, choose **Pair a device**, and enter the address and code in the agent (button at the top right).
3. Go to **Live monitoring** and send a session request.
4. Agree to it in the agent. The camera turns on only then.

If PowerShell blocks the scripts: `Set-ExecutionPolicy -Scope Process Bypass`. On Linux use `scripts/setup.sh`,
`scripts/run-cloud.sh` and `agent/.venv/bin/visionguard-agent`.

## Documentation

- [User guide](docs/USER_GUIDE.md): operators, reviewers and monitored people
- [Architecture](docs/ARCHITECTURE.md): design, protocol, security model, decisions
- [Deployment](docs/DEPLOYMENT.md): production, backups, agent installation
- [Testing and measured results](docs/TESTING.md): what was tested, and what was not
- [Development checklist](docs/CHECKLIST.md)
