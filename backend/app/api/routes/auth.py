from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, rate_limit, settings_dep
from app.core.config import Settings
from app.core.errors import AuthenticationError, ConflictError, ValidationFailedError
from app.core.security import (
    create_access_token,
    hash_password,
    needs_rehash,
    validate_password_strength,
    verify_password,
)
from app.database.session import get_db
from app.models import User, UserSettings
from app.schemas.api import LoginRequest, RegisterRequest, TokenResponse, UserOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])
_auth_limit = [Depends(rate_limit("auth", "rate_limit_auth_per_minute"))]


def _token_response(user: User, settings: Settings) -> TokenResponse:
    token, expires_in = create_access_token(user.id, settings)
    return TokenResponse(access_token=token, expires_in=expires_in, user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
             summary="Create an account and receive an access token", dependencies=_auth_limit)
def register(body: RegisterRequest, db: Session = Depends(get_db),
             settings: Settings = Depends(settings_dep)) -> TokenResponse:
    problems = validate_password_strength(body.password, settings.password_min_length)
    if problems:
        raise ValidationFailedError("Password " + ", ".join(problems), details={"field": "password"})
    email = body.email.lower()
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise ConflictError("An account with this email already exists")
    user = User(email=email, full_name=body.full_name, hashed_password=hash_password(body.password))
    user.settings = UserSettings()
    db.add(user)
    db.commit()
    logger.info("user_registered", extra={"user_id": user.id})
    return _token_response(user, settings)


@router.post("/login", response_model=TokenResponse, summary="Exchange credentials for an access token",
             dependencies=_auth_limit)
def login(body: LoginRequest, db: Session = Depends(get_db),
          settings: Settings = Depends(settings_dep)) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    # verify_password runs a full Argon2 check even for unknown emails (timing equalisation).
    if not verify_password(body.password, user.hashed_password if user else None) or user is None:
        logger.info("login_failed")
        raise AuthenticationError("Incorrect email or password")
    if not user.is_active:
        raise AuthenticationError("Account is disabled")
    if needs_rehash(user.hashed_password):
        user.hashed_password = hash_password(body.password)
        db.commit()
    logger.info("login_succeeded", extra={"user_id": user.id})
    return _token_response(user, settings)


@router.get("/me", response_model=UserOut, summary="Current user profile")
def me(user: User = Depends(get_current_user)) -> User:
    return user
