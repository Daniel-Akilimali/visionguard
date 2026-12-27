"""Entry point: runs the agent and opens its console window."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import platformdirs
import uvicorn

from . import __version__


def _open_console(url: str) -> None:
    """Prefer a chrome-less app window; fall back to the default browser."""
    candidates = [shutil.which(n) for n in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome")]
    if sys.platform == "win32":
        for base in filter(None, (os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"))):
            candidates += [f"{base}\\Microsoft\\Edge\\Application\\msedge.exe",
                           f"{base}\\Google\\Chrome\\Application\\chrome.exe"]
    for exe in candidates:
        if exe and Path(exe).exists():
            subprocess.Popen([exe, f"--app={url}", "--window-size=1180,800"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)


def _setup_logging(data_dir: Path) -> None:
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(
        data_dir / "agent.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
    if sys.stderr is not None:  # None in a windowed build
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="visionguard-agent", description="VisionGuard local AI monitoring agent")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data-dir", type=Path, default=Path(platformdirs.user_data_dir("VisionGuard", False)))
    ap.add_argument("--no-window", action="store_true", help="do not open the console window")
    ap.add_argument("--list-cameras", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    if args.list_cameras:
        from .camera.devices import list_cameras
        for c in list_cameras():
            print(f"{c.index}: {c.name}")
        return 0

    args.data_dir.mkdir(parents=True, exist_ok=True)
    key_file = args.data_dir / "console.url"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            # Already running: just bring the console back.
            if key_file.exists() and not args.no_window:
                _open_console(key_file.read_text().strip())
                return 0
            print(f"Port {args.port} is already in use", file=sys.stderr)
            return 1

    _setup_logging(args.data_dir)
    from .controller import AgentController
    from .local.app import create_app

    key = secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{args.port}/?key={key}"
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(url)
    app = create_app(AgentController(args.data_dir), key, args.port)
    if not args.no_window:
        threading.Timer(1.5, _open_console, (url,)).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False,
                    timeout_graceful_shutdown=3)
    finally:
        key_file.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
