"""Device secret storage: the OS credential vault, or an owner-only file where none exists."""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)
SERVICE = "VisionGuard Agent"


class CredentialVault:
    def __init__(self, data_dir: Path, use_keyring: bool = True):
        self._file = data_dir / "device.secret"
        self._use_keyring = use_keyring

    def save(self, device_id: str, secret: str) -> None:
        if self._use_keyring:
            try:
                import keyring

                keyring.set_password(SERVICE, device_id, secret)
                self._file.unlink(missing_ok=True)
                return
            except Exception as exc:  # noqa: BLE001 - headless Linux often has no keyring
                log.warning("system credential vault unavailable (%s); using a private file", type(exc).__name__)
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secret)

    def load(self, device_id: str) -> str | None:
        if self._file.exists():
            return self._file.read_text().strip()
        if self._use_keyring:
            try:
                import keyring

                return keyring.get_password(SERVICE, device_id)
            except Exception:  # noqa: BLE001
                return None
        return None

    def delete(self, device_id: str) -> None:
        self._file.unlink(missing_ok=True)
        if self._use_keyring:
            try:
                import keyring

                keyring.delete_password(SERVICE, device_id)
            except Exception:  # noqa: BLE001
                pass
