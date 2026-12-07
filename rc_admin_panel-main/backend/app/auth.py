from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .context import AppContext, get_ctx
from .db import utcnow
from .errors import ApiError
from .models import AdminUser, AuditLog
from .security import decode_token, hash_password

ROLES = ("admin", "operator")


def user_from_token(ctx: AppContext, token: str | None) -> AdminUser | None:
    if not token:
        return None
    claims = decode_token(ctx.jwt_secret, token)
    if not claims:
        return None
    try:
        uid = int(claims.get("sub", ""))
    except ValueError:
        return None
    with ctx.db.session() as s:
        u = s.get(AdminUser, uid)
        if u is None or not u.is_active:
            return None
        s.expunge(u)
        return u


def current_user(request: Request, ctx: AppContext = Depends(get_ctx)) -> AdminUser:
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    user = user_from_token(ctx, token)
    if user is None:
        raise ApiError("UNAUTHORIZED")
    return user


def require_role(*roles: str) -> Callable[..., AdminUser]:
    def dep(user: AdminUser = Depends(current_user)) -> AdminUser:
        if user.role not in roles:
            raise ApiError("FORBIDDEN")
        return user

    return dep


any_staff = require_role("admin", "operator")
admin_only = require_role("admin")


def audit(
    s: Session,
    user: AdminUser,
    action: str,
    target_type: str | None = None,
    target_id: Any = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    s.add(
        AuditLog(
            created_at=utcnow(),
            admin_user_id=user.id,
            admin_email=user.email,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details_json=details,
            ip=ip,
        )
    )


def bootstrap_admin(s: Session, email: str, password: str) -> bool:
    """Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD if no admin exists yet."""
    if not email or not password:
        return False
    has_admin = s.execute(select(AdminUser).where(AdminUser.role == "admin")).scalars().first()
    if has_admin is not None:
        return False
    existing = s.execute(select(AdminUser).where(AdminUser.email == email.lower())).scalar_one_or_none()
    if existing:
        existing.role = "admin"
        existing.is_active = True
        return True
    s.add(AdminUser(email=email.lower(), password_hash=hash_password(password), role="admin", is_active=True))
    return True
