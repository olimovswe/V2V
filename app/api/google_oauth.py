import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import ALGORITHM, set_auth_cookies
from app.models.db import User, UserIdentity
from app.services.google_auth import GoogleAuthError, build_google_authorization_url, exchange_google_code

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
GOOGLE_STATE_COOKIE = "v2v_google_oauth"
GOOGLE_STATE_MAX_AGE = 600


@router.get("/google/start", include_in_schema=False)
async def google_start(request: Request) -> RedirectResponse:
    if not settings.google_auth_enabled:
        return RedirectResponse("/?auth_error=google_unavailable", status_code=status.HTTP_303_SEE_OTHER)

    if request.url.hostname not in {"v2v.best", "www.v2v.best"}:
        return RedirectResponse("https://v2v.best/api/v1/auth/google/start", status_code=status.HTTP_302_FOUND)

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    now = datetime.now(timezone.utc)
    state_cookie = jwt.encode(
        {
            "purpose": "google_login",
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "iat": now,
            "exp": now + timedelta(seconds=GOOGLE_STATE_MAX_AGE),
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )
    response = RedirectResponse(
        build_google_authorization_url(state, nonce, verifier),
        status_code=status.HTTP_302_FOUND,
    )
    response.set_cookie(
        GOOGLE_STATE_COOKIE,
        state_cookie,
        max_age=GOOGLE_STATE_MAX_AGE,
        httponly=True,
        secure=settings.environment == "production",
        samesite="none" if settings.environment == "production" else "lax",
        path="/",
    )
    return response


async def google_callback(request: Request, values: dict[str, Any]) -> RedirectResponse:
    def finish(error_code: str | None = None) -> RedirectResponse:
        target = "/" if error_code is None else f"/?auth_error={error_code}"
        response = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
        response.delete_cookie(GOOGLE_STATE_COOKIE, path="/", samesite="none")
        return response

    if not settings.google_auth_enabled:
        return finish("google_unavailable")

    state = values.get("state")
    state_cookie = request.cookies.get(GOOGLE_STATE_COOKIE, "")
    if not isinstance(state, str) or not state or not state_cookie:
        return finish("google_state")
    try:
        state_data = jwt.decode(
            state_cookie,
            settings.secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "state", "nonce", "verifier", "purpose"]},
        )
    except jwt.PyJWTError:
        return finish("google_state")
    if (
        state_data.get("purpose") != "google_login"
        or not hmac.compare_digest(str(state_data.get("state", "")), state)
    ):
        return finish("google_state")
    if values.get("error"):
        return finish("google_cancelled")
    code = values.get("code")
    if not isinstance(code, str) or not code:
        return finish("google_failed")

    try:
        claims = await exchange_google_code(
            code,
            str(state_data["verifier"]),
            str(state_data["nonce"]),
        )
    except GoogleAuthError:
        return finish("google_failed")

    google_subject = claims["sub"]
    email = claims["email"].strip().lower()
    try:
        async with AsyncSessionLocal() as session:
            identity = await session.scalar(
                select(UserIdentity).where(
                    UserIdentity.provider == "google",
                    UserIdentity.provider_user_id == google_subject,
                )
            )
            user = await session.get(User, identity.user_id) if identity else None
            if identity is None:
                existing_email = await session.scalar(select(User).where(User.email == email))
                if existing_email is not None:
                    return finish("google_email_exists")
                user = User(
                    email=email,
                    password_hash=None,
                    free_seconds_left=settings.default_free_seconds,
                    role="user",
                )
                session.add(user)
                await session.flush()
                session.add(UserIdentity(user_id=user.id, provider="google", provider_user_id=google_subject))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()
                    identity = await session.scalar(
                        select(UserIdentity).where(
                            UserIdentity.provider == "google",
                            UserIdentity.provider_user_id == google_subject,
                        )
                    )
                    user = await session.get(User, identity.user_id) if identity else None
                    if user is None:
                        return finish("google_email_exists")
            if user is None:
                return finish("google_failed")
            if not user.is_active:
                return finish("google_blocked")
            user_id = user.id
    except SQLAlchemyError:
        return finish("google_failed")

    response = finish()
    set_auth_cookies(response, user_id)
    return response
