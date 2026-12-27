"""Request dependencies: current user, permissions, audit trail."""
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AuditLog, User
from .security import read_token

ROLES = ("admin", "operator", "reviewer", "viewer")
PERMISSIONS: dict[str, set[str]] = {
    "read": set(ROLES),
    "sessions.manage": {"admin", "operator"},
    "devices.manage": {"admin", "operator"},
    "events.review": {"admin", "reviewer"},
    "reports.export": {"admin", "operator", "reviewer"},
    "profiles.manage": {"admin"},
    "org.manage": {"admin"},
    "audit.read": {"admin"},
}

Db = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


def user_from_token(db: Session, token: str | None) -> User | None:
    claims = read_token(token, "dashboard") if token else None
    user = db.get(User, claims["sub"]) if claims else None
    return user if user and user.active else None


def current_user(db: Db, cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> User:
    user = user_from_token(db, cred.credentials if cred else None)
    if user is None:
        raise HTTPException(401, "Sign in to continue", {"WWW-Authenticate": "Bearer"})
    return user


def allowed(user: User, permission: str) -> bool:
    return user.role in PERMISSIONS[permission]


def require(permission: str):
    def check(user: Annotated[User, Depends(current_user)]) -> User:
        if not allowed(user, permission):
            raise HTTPException(403, "Your role does not allow this action")
        return user
    return Depends(check)


Reader = Annotated[User, require("read")]


def client_ip(request: Request) -> str:
    header = get_settings().client_ip_header
    if header and (ip := request.headers.get(header)):
        return ip.split(",")[0].strip()[:45]
    # Uvicorn resolves X-Forwarded-For only from trusted proxies (--forwarded-allow-ips).
    return request.client.host if request.client else "unknown"


def audit(db: Session, action: str, *, user: User | None = None, org_id: str | None = None, actor_type: str = "user",
          actor_id: str | None = None, actor_name: str = "", target: str = "", request: Request | None = None,
          **detail) -> None:
    db.add(AuditLog(
        org_id=org_id or (user.org_id if user else None), actor_type=actor_type,
        actor_id=actor_id or (user.id if user else None), actor_name=actor_name or (user.email if user else ""),
        action=action, target=target[:200], ip=client_ip(request) if request else None, detail=detail))


def owned(db: Session, model, id_: str, user: User):
    """Fetch by id inside the caller's organisation. Other organisations' ids look nonexistent."""
    row = db.get(model, id_)
    if row is None or row.org_id != user.org_id:
        raise HTTPException(404, "Not found")
    return row
