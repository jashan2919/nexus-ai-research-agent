from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import container_dep, get_current_user, rate_limit, settings_dep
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
from app.demo import SUGGESTED_QUESTIONS, corpus_files
from app.models import User, UserSettings
from app.schemas.api import DemoInfo, LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services.container import Container
from app.services.demo import start_demo_workspace

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])
_auth_limit = [Depends(rate_limit("auth", "rate_limit_auth_per_minute", per_ip=True))]


def _token_response(user: User, settings: Settings, expires_minutes: int | None = None) -> TokenResponse:
    token, expires_in = create_access_token(user.id, settings, expires_minutes=expires_minutes)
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


@router.get("/demo", response_model=DemoInfo, summary="Whether the public demo is available, and what it contains")
def demo_info(settings: Settings = Depends(settings_dep)) -> DemoInfo:
    return DemoInfo(enabled=settings.demo_enabled, ttl_minutes=settings.demo_ttl_minutes,
                    documents=[p.name for p in corpus_files()] if settings.demo_enabled else [],
                    suggested_questions=SUGGESTED_QUESTIONS if settings.demo_enabled else [])


@router.post("/demo", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
             summary="Start a temporary demo workspace with sample documents (no sign-up, no API key)",
             dependencies=[Depends(rate_limit("demo", "rate_limit_demo_per_minute", per_ip=True))])
def start_demo(db: Session = Depends(get_db), container: Container = Depends(container_dep)) -> TokenResponse:
    user = start_demo_workspace(db, container)
    # The token lives exactly as long as the workspace.
    return _token_response(user, container.settings, expires_minutes=container.settings.demo_ttl_minutes)


@router.get("/me", response_model=UserOut, summary="Current user profile")
def me(user: User = Depends(get_current_user)) -> User:
    return user
