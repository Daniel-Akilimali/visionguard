#!/usr/bin/env bash
# Linux/macOS setup.  ./scripts/setup.sh [--agent-only]
# Debian/Ubuntu prerequisites: sudo apt install python3-venv libgl1 libegl1 libgles2 libglib2.0-0
# Camera access: sudo usermod -aG video "$USER"  (then sign in again)
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
parts=(agent server); [ "${1:-}" = "--agent-only" ] && parts=(agent)
for part in "${parts[@]}"; do
  [ -d "$root/$part/.venv" ] || "${PYTHON:-python3}" -m venv "$root/$part/.venv"
  "$root/$part/.venv/bin/pip" install -q -e "$root/shared" -e "$root/$part[dev]"
done
if [ "${1:-}" != "--agent-only" ]; then (cd "$root/web" && npm ci --no-audit --no-fund && npm run build); fi
echo "Ready. Cloud: scripts/run-cloud.sh   Agent: agent/.venv/bin/visionguard-agent"
