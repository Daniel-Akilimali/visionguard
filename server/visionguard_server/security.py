"""Password hashing, tokens and login throttling."""
import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select

from .config import get_settings
from .db import SessionLocal, utcnow

_hasher = PasswordHasher()  # argon2id with library-recommended cost
_DUMMY = _hasher.hash("not-a-real-password")
# No 0/O, 1/I/L: codes are read aloud and typed by hand.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    """Takes the same time whether or not the account exists."""
    try:
        return _hasher.verify(hashed or _DUMMY, password) and hashed is not None
    except (VerificationError, InvalidHashError):
        return False


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def new_pairing_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def hash_pairing_code(code: str) -> str:
    return sha256("pair:" + "".join(c for c in code.upper() if c.isalnum()))


def issue_token(subject: str, audience: str, minutes: int) -> str:
    now = utcnow()
    return jwt.encode({"sub": subject, "aud": audience, "iat": now, "exp": now + timedelta(minutes=minutes),
                       "jti": secrets.token_hex(8)}, get_settings().secret_key, algorithm="HS256")


def read_token(token: str, audience: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"], audience=audience,
                          options={"require": ["exp", "sub", "aud"]})
    except jwt.PyJWTError:
        return None


class RateLimiter:
    """Sliding window. Kept in memory, or in the database when several API instances run."""

    def __init__(self, name: str, limit: int, window_s: float):
        self.name = name
        self.limit, self.window = limit, window_s
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _allow_shared(self, key: str) -> bool:
        from .models import RateHit
        hashed, now = sha256(f"{self.name}|{key}"), utcnow()
        with SessionLocal() as db:
            db.execute(select(func.pg_advisory_xact_lock(int(hashed[:15], 16))))  # parallel guesses cannot slip past the count
            n = db.scalar(select(func.count()).select_from(RateHit).where(
                RateHit.key == hashed, RateHit.at > now - timedelta(seconds=self.window)))
            if n >= self.limit:
                return False
            db.add(RateHit(key=hashed, at=now))
            db.commit()
            return True

    def allow(self, key: str) -> bool:
        if get_settings().cluster:
            return self._allow_shared(key)
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window})
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def clear(self, key: str | None = None) -> None:
        if key is not None and get_settings().cluster:
            from .models import RateHit
            with SessionLocal() as db:
                db.execute(delete(RateHit).where(RateHit.key == sha256(f"{self.name}|{key}")))
                db.commit()
            return
        with self._lock:
            self._hits.clear() if key is None else self._hits.pop(key, None)


login_by_account = RateLimiter("login-account", 8, 300)
login_by_ip = RateLimiter("login-ip", 40, 300)
pairing_by_ip = RateLimiter("pair", 10, 300)
register_by_ip = RateLimiter("register", 10, 3600)
