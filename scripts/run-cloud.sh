#!/usr/bin/env bash
# Runs the cloud platform at http://127.0.0.1:8000 (SQLite, for evaluation and development).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root/server"
export VG_STATIC_DIR="$root/web/dist"
.venv/bin/python -m alembic upgrade head
exec .venv/bin/python -m uvicorn visionguard_server.main:app --host 127.0.0.1 --port 8000
