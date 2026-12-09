"""Shared FastAPI dependencies: authentication, ownership lookups and rate limiting."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AuthenticationError, NotFoundError, RateLimitedError
from app.core.security import decode_access_token
from app.database.session import get_db, session_factory
from app.models import User
from app.services.container import Container, get_container
from app.services.demo import demo_expired

_bearer = HTTPBearer(auto_error=False, description="JWT access token from /auth/login")

# Upper bound for integer query parameters. Larger values overflow the database's integer types and
# would fail as a 500; with this bound they are rejected as a 422.
MAX_QUERY_INT = 2**31 - 1

ModelT = TypeVar("ModelT")


def container_dep() -> Container:
    return get_container()


def settings_dep(container: Container = Depends(container_dep)) -> Settings:
    return container.settings


def _authenticate(request: Request, credentials: HTTPAuthorizationCredentials | None, db: Session,
                  settings: Settings) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Not authenticated")
    claims = decode_access_token(credentials.credentials, settings)
    user = db.get(User, claims["sub"])
    if user is None or not user.is_active:
        raise AuthenticationError("User not found or inactive")
    if demo_expired(user):
        raise AuthenticationError("This demo workspace has expired")
    request.state.user_id = user.id
    return user


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> User:
    return _authenticate(request, credentials, db, settings)


def get_current_user_id(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(settings_dep),
) -> str:
    """Authenticate in a session closed before the response starts. For long-lived responses (SSE):
    a request-scoped session from ``get_db`` stays open, holding a pooled connection, until the
    response ends, so each open stream would take a connection for up to SSE_MAX_SECONDS."""
    with session_factory()() as db:
        return _authenticate(request, credentials, db, settings).id


def get_owned(db: Session, model: type[ModelT], object_id: str, owner_id: str, label: str) -> ModelT:
    """Fetch an object owned by the user. Missing *and* foreign objects both return 404,
    so the API never reveals whether another user's resource exists."""
    obj = db.get(model, object_id)
    if obj is None or getattr(obj, "owner_id", None) != owner_id:
        raise NotFoundError(f"{label} not found")
    return obj


def _client_ip(request: Request) -> str:
    return f"ip:{request.client.host if request.client else 'unknown'}"


def _client_identity(request: Request, settings: Settings) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            sub = jwt.decode(auth[7:], settings.secret_key.get_secret_value(),
                             algorithms=[settings.jwt_algorithm], options={"verify_exp": False}).get("sub")
            if sub:
                return f"user:{sub}"
        except jwt.PyJWTError:
            pass
    return _client_ip(request)


def rate_limit(bucket: str, setting_name: str, *, per_ip: bool = False) -> Callable[..., None]:
    """Sliding-window limit of ``settings.<setting_name>`` requests per minute, per user or per IP.

    ``per_ip`` is for endpoints that create or prove an identity (login, register, demo start).
    They must never be keyed by a token: every new account or demo would otherwise bring a fresh bucket.
    """

    def dependency(request: Request, container: Container = Depends(container_dep)) -> None:
        settings = container.settings
        if not settings.rate_limit_enabled:
            return
        limit = int(getattr(settings, setting_name))
        identity = _client_ip(request) if per_ip else _client_identity(request, settings)
        result = container.rate_limiter.hit(f"{bucket}:{identity}", limit, 60)
        if not result.allowed:
            raise RateLimitedError(f"Rate limit exceeded for {bucket}; retry in {result.retry_after}s",
                                   retry_after=result.retry_after)

    return dependency
