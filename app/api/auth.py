import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.security import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    ALGORITHM,
    get_current_user,
    hash_password,
    require_csrf,
    set_auth_cookies,
    verify_password,
)
from app.models.db import User
from app.models.schemas import AuthResponse, LoginRequest, RegisterRequest, UserResponse
from app.services.telegram_auth import (
    TelegramAuthError,
    build_telegram_authorization_url,
    exchange_telegram_code,
)

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
TELEGRAM_STATE_COOKIE = "v2v_telegram_oauth"
TELEGRAM_STATE_MAX_AGE = 600


def user_response(user: User) -> UserResponse:
    if user.role == "user":
        role: Literal["user", "admin"] = "user"
    elif user.role == "admin":
        role = "admin"
    else:
        raise ValueError("Database user has an unsupported role")
    return UserResponse(
        id=user.id,
        email=user.email,
        telegram_username=user.telegram_username,
        role=role,
        free_seconds_left=user.free_seconds_left,
        created_at=user.created_at,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    role: Literal["user"] = "user"
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        free_seconds_left=settings.default_free_seconds,
        role=role,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bu email band") from exc
    await session.refresh(user)
    set_auth_cookies(response, user.id)
    return AuthResponse(user=user_response(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    user = await session.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email yoki parol noto'g'ri")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Akkaunt vaqtincha bloklangan")
    set_auth_cookies(response, user.id)
    return AuthResponse(user=user_response(user))


@router.get("/providers")
async def auth_providers() -> dict[str, bool]:
    return {
        "telegram_enabled": settings.telegram_auth_enabled,
        "google_enabled": settings.google_auth_enabled,
    }


@router.get("/telegram/start", include_in_schema=False)
async def telegram_start() -> RedirectResponse:
    if not settings.telegram_auth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram login hali sozlanmagan",
        )

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    authorization_url = build_telegram_authorization_url(state, nonce, verifier)
    now = datetime.now(timezone.utc)
    state_cookie = jwt.encode(
        {
            "purpose": "telegram_login",
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "iat": now,
            "exp": now + timedelta(seconds=TELEGRAM_STATE_MAX_AGE),
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )
    response = RedirectResponse(authorization_url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        TELEGRAM_STATE_COOKIE,
        state_cookie,
        max_age=TELEGRAM_STATE_MAX_AGE,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path="/api/v1/auth/telegram",
    )
    return response


@router.get("/telegram/callback", include_in_schema=False)
async def telegram_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    def redirect_with_error(error_code: str | None = None) -> RedirectResponse:
        target = "/" if error_code is None else f"/?auth_error={error_code}"
        response = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
        response.delete_cookie(
            TELEGRAM_STATE_COOKIE,
            path="/api/v1/auth/telegram",
            samesite="lax",
        )
        return response

    state_cookie = request.cookies.get(TELEGRAM_STATE_COOKIE, "")
    if not state or not state_cookie:
        return redirect_with_error("telegram_state")
    try:
        state_data = jwt.decode(
            state_cookie,
            settings.secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "state", "nonce", "verifier", "purpose"]},
        )
    except jwt.PyJWTError:
        return redirect_with_error("telegram_state")
    if (
        state_data.get("purpose") != "telegram_login"
        or not hmac.compare_digest(str(state_data.get("state", "")), state)
    ):
        return redirect_with_error("telegram_state")
    if error:
        return redirect_with_error("telegram_cancelled")
    if not code:
        return redirect_with_error("telegram_failed")

    try:
        claims = await exchange_telegram_code(
            code,
            str(state_data["verifier"]),
            str(state_data["nonce"]),
        )
    except TelegramAuthError:
        return redirect_with_error("telegram_failed")

    telegram_user_id = str(claims["sub"])
    username = claims.get("preferred_username")
    telegram_username = username.strip().lstrip("@")[:64] if isinstance(username, str) and username.strip() else None
    role: Literal["user"] = "user"
    user = await session.scalar(select(User).where(User.telegram_user_id == telegram_user_id))
    if user is None:
        user = User(
            telegram_user_id=telegram_user_id,
            telegram_username=telegram_username,
            free_seconds_left=settings.default_free_seconds,
            role=role,
        )
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            user = await session.scalar(select(User).where(User.telegram_user_id == telegram_user_id))
            if user is None:
                return redirect_with_error("telegram_failed")
    elif telegram_username != user.telegram_username and telegram_username is not None:
        user.telegram_username = telegram_username
        await session.commit()
    if not user.is_active:
        return redirect_with_error("telegram_blocked")

    response = redirect_with_error()
    set_auth_cookies(response, user.id)
    return response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def logout(response: Response) -> Response:
    response.delete_cookie(ACCESS_COOKIE, path="/", samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="lax")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(get_current_user)) -> UserResponse:
    return user_response(user)
