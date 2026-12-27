"""Vercel build step: brings the production database up to date before the new version goes live."""
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if os.environ.get("VERCEL_ENV") == "production":
    os.environ["VG_DATABASE_URL"] = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ["DATABASE_URL"]
    sys.path[:0] = [str(root / "server"), str(root / "shared")]
    os.chdir(root / "server")
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")
    print("database is up to date")
