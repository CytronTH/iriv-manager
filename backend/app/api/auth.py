"""Authentication endpoints (login, logout, session check, change password)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.core.security import (
    COOKIE_NAME,
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.schemas import ChangePasswordRequest, GenericActionResponse, LoginRequest, UserInfo

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserInfo)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    container: AppContainer = Depends(get_container),
) -> UserInfo:
    client_ip = request.client.host if request.client else "unknown"
    blocked, retry_after = container.rate_limiter.is_blocked(client_ip)
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Try again in {retry_after}s.",
        )

    user = container.db.get_user(body.username.strip())
    if user is None or not verify_password(body.password, user["password_hash"]):
        container.rate_limiter.record_failure(client_ip)
        container.db.add_log("WARN", "AUTH", f"Failed login attempt for '{body.username}' from {client_ip}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    container.rate_limiter.reset(client_ip)
    secret = container.db.get_setting("jwt_secret")
    token = create_access_token(
        username=user["username"],
        secret_key=secret,
        ttl_hours=container.config.session_ttl_hours,
    )
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=container.config.cookie_secure,
        max_age=container.config.session_ttl_hours * 3600,
        path="/",
    )
    container.db.add_log("INFO", "AUTH", f"Admin '{user['username']}' signed in from {client_ip}")
    return UserInfo(
        username=user["username"],
        must_change_password=bool(user["must_change_password"]),
        mode="mock" if container.config.mode == "mock" else "hardware",
    )


@router.post("/logout", response_model=GenericActionResponse)
async def logout(
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    response.delete_cookie(key=COOKIE_NAME, path="/")
    container.db.add_log("INFO", "AUTH", f"Admin '{user['username']}' signed out")
    return GenericActionResponse(ok=True, message="Signed out")


@router.get("/me", response_model=UserInfo)
async def me(
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> UserInfo:
    return UserInfo(
        username=user["username"],
        must_change_password=bool(user["must_change_password"]),
        mode="mock" if container.config.mode == "mock" else "hardware",
    )


@router.post("/change-password", response_model=GenericActionResponse)
async def change_password(
    body: ChangePasswordRequest,
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    if not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    container.db.update_user_password(user["username"], hash_password(body.new_password))
    container.db.add_log("INFO", "AUTH", f"Admin '{user['username']}' changed password")
    return GenericActionResponse(ok=True, message="Password updated successfully")
