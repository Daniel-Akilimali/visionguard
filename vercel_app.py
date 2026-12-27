"""Entry point on Vercel (docs/DEPLOYMENT.md, "Vercel"). Maps the host's settings to ours, then loads the normal API."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "shared")]


def configure() -> None:
    env = os.environ
    names = ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL")
    defaults = {
        "VG_ENVIRONMENT": "production",
        "VG_CLUSTER": "true",
        "VG_SOCKET_MAX_S": "270",  # connections end with the function, after 300 s
        "VG_CLIENT_IP_HEADER": "x-real-ip",
        "VG_DATABASE_URL": env.get("DATABASE_URL"),
        "VG_LISTEN_DATABASE_URL": env.get("DATABASE_URL_UNPOOLED"),
        "VG_CRON_SECRET": env.get("CRON_SECRET"),
        "VG_ALLOWED_ORIGINS": "[" + ",".join(f'"https://{env[n]}"' for n in names if env.get(n)) + "]",
    }
    for name, value in defaults.items():
        if value:
            env.setdefault(name, value)


configure()

from visionguard_server.main import app  # noqa: E402, F401
