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
from app.database.session import get_db
from app.models import User
from app.services.container import Container, get_container
from app.services.demo import demo_expired

_bearer = HTTPBearer(auto_error=False, description="JWT access token from /auth/login")

ModelT = TypeVar("ModelT")


def container_dep() -> Container:
    return get_container()


def settings_dep(container: Container = Depends(container_dep)) -> Settings:
    return container.settings


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> User:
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


def get_owned(db: Session, model: type[ModelT], object_id: str, owner_id: str, label: str) -> ModelT:
    """Fetch an object owned by the user. Missing *and* foreign objects both return 404,
    so the API never reveals whether another user's resource exists."""
    obj = db.get(model, object_id)
    if obj is None or getattr(obj, "owner_id", None) != owner_id:
        raise NotFoundError(f"{label} not found")
    return obj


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
    return f"ip:{request.client.host if request.client else 'unknown'}"


def rate_limit(bucket: str, setting_name: str) -> Callable[..., None]:
    """Per-identity sliding-window limit of ``settings.<setting_name>`` requests per minute."""

    def dependency(request: Request, container: Container = Depends(container_dep)) -> None:
        settings = container.settings
        if not settings.rate_limit_enabled:
            return
        limit = int(getattr(settings, setting_name))
        result = container.rate_limiter.hit(f"{bucket}:{_client_identity(request, settings)}", limit, 60)
        if not result.allowed:
            raise RateLimitedError(f"Rate limit exceeded for {bucket}; retry in {result.retry_after}s",
                                   retry_after=result.retry_after)

    return dependency
