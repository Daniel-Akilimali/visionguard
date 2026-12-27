# Deployment

## Cloud platform with Docker

Requirements: a Linux server with Docker Compose, ports 80 and 443 open, and a domain name pointing at it.

```bash
cp .env.example .env     # fill in the domain and two generated secrets
docker compose up -d --build
curl https://YOUR_DOMAIN/readyz
```

Caddy obtains the HTTPS certificate. The API applies database migrations when it starts. Create your organisation, then
set `VG_ALLOW_REGISTRATION=false` and run `docker compose up -d` so that others can join only by invitation.

**Other hosts.** `server/Dockerfile` runs on any container platform that supports WebSockets: set the variables below and
point it at a managed PostgreSQL. Run exactly one instance, or set `VG_CLUSTER=true`. Serve `web/dist` from the same domain and route `/api` and
`/ws` to the API, or set `VG_STATIC_DIR` to let the API serve it.

| Variable | Default | Meaning |
|---|---|---|
| `VG_ENVIRONMENT` | `development` | `production` enables secure cookies and HSTS and refuses unsafe settings |
| `VG_DATABASE_URL` | local SQLite | `postgresql://user:password@host/db` |
| `VG_SECRET_KEY` | development value | Signs tokens; at least 32 random characters. Changing it signs everyone out |
| `VG_ALLOWED_ORIGINS` | local addresses | JSON list of `https://` dashboard origins |
| `VG_ALLOWED_HOSTS` | `["*"]` | JSON list of accepted host names |
| `VG_ALLOW_REGISTRATION` | `true` | Whether strangers can create organisations |
| `VG_DEVICE_OFFLINE_GRACE_S` | `180` | Silence before a running session is marked interrupted |
| `VG_AUDIT_RETENTION_DAYS` | `365` | Audit log lifetime |
| `VG_CLUSTER` | `false` | Several API instances share live state through PostgreSQL |
| `VG_LISTEN_DATABASE_URL` | same database | Direct (unpooled) address, if `VG_DATABASE_URL` goes through a pooler |
| `VG_SOCKET_MAX_S` | `0` (never) | Renew live connections after this many seconds |
| `VG_CLIENT_IP_HEADER` | none | Header with the client address. Only one the host always overwrites |
| `VG_CRON_SECRET` | none | Enables `/api/internal/maintenance` for a daily scheduled call |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies whose client addresses are trusted. Needed for correct rate limiting |

## Vercel

`vercel.json` deploys the dashboard and the API as one project, with `vercel_app.py` as the API's entry point. It uses
Vercel Services, which is in beta.

```bash
vercel link
vercel integration add neon -e production --meta region=fra1 --no-env-pull   # PostgreSQL, next to the API
vercel env add VG_SECRET_KEY production --sensitive                           # 64 random hex characters
vercel env add CRON_SECRET production --sensitive
vercel deploy --prod
```

- **Updates:** connect the repository once with `vercel git connect`. Each push to `main` is then built by Vercel, and a
  deployment check holds the live site on the previous version until the CI job `ready-for-production` passes.
- With that check in place `vercel deploy --prod` is held too: publish by pushing to `main`.
- A held version has already updated the database, so migrations must keep working with the previous version.
- Production builds apply database migrations before the new version goes live.
- Preview deployments have no database, so only their pages work.
- Vercel ends connections after 300 seconds on the Hobby plan. The API renews them at 270 seconds and agents reconnect
  within about a second; nothing is lost.
- To allow sign-up by invitation only: `vercel env add VG_ALLOW_REGISTRATION production --value false`, then deploy again.
- The Hobby plan is for non-commercial use.

## Operations

- **Health:** `/healthz` (process) and `/readyz` (database).
- **Logs:** `docker compose logs -f api`
- **Update:** `git pull && docker compose up -d --build`. Back up first.
- **Backup:** run daily and copy the file off the server.
  ```bash
  docker compose exec -T db pg_dump -U visionguard -Fc visionguard > "visionguard-$(date +%F).dump"
  ```
- **Restore:**
  ```bash
  docker compose stop api
  docker compose exec -T db pg_restore -U visionguard -d visionguard --clean --if-exists < visionguard-DATE.dump
  docker compose start api
  ```
  Practise a restore before you need one. Keep `.env` in a password manager; it is not in the dump.
- **Retention:** administrators set it under Settings. Deletion is permanent. Backups keep older data until you delete them.

## Agent on Windows

Build once with `.\scripts\build-agent.ps1` (needs `agent\.venv\Scripts\python -m pip install pyinstaller`). Give people
`agent\dist\VisionGuardAgent-windows.zip`. They extract it and run, without administrator rights:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

This adds **VisionGuard Agent** to the Start menu. `-Uninstall` removes it; `-Uninstall -RemoveData` also deletes local
records. The build is not code-signed, so SmartScreen may warn. Sign `VisionGuardAgent.exe` with your certificate before
wide distribution.

## Agent on Linux

```bash
sudo apt install python3-venv libgl1 libegl1 libgles2 libglib2.0-0
sudo usermod -aG video "$USER"     # then sign in again
./scripts/setup.sh --agent-only
agent/.venv/bin/visionguard-agent
```

Local data: `%LOCALAPPDATA%\VisionGuard` on Windows, `~/.local/share/VisionGuard` on Linux, including `agent.log`.

## Problems

| Symptom | Try |
|---|---|
| Camera not found or black | Close other camera apps. Windows: Settings > Privacy > Camera > allow desktop apps |
| Agent shows "Offline" | Hover over the connection button for the reason. The server needs a valid HTTPS certificate |
| Dashboard shows the outline, not video | Expected on another computer. On the monitored one, allow local network access if the browser asks |
| Low frame rate | Lower "Analysed frames per second" in the profile, and close other heavy programs |

## Before monitoring real people

You are responsible for a lawful basis. In many places webcam monitoring needs notice, consent that can be refused without
penalty, an impact assessment, and an alternative for people who cannot be monitored fairly. Get local advice.
