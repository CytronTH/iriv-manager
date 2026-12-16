"""Shared FastAPI dependencies and container access."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.config import AppConfig
from app.core.gpio_power import GpioPowerController
from app.core.network_manager import NetworkManagerAdapter
from app.core.security import COOKIE_NAME, LoginRateLimiter, decode_access_token
from app.database import Database
from app.services.modem_service import ModemService
from app.services.watchdog_service import WatchdogService


@dataclass
class AppContainer:
    config: AppConfig
    db: Database
    network: NetworkManagerAdapter
    gpio: GpioPowerController
    modem: ModemService
    watchdog: WatchdogService
    rate_limiter: LoginRateLimiter


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def get_current_user(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    secret = container.db.get_setting("jwt_secret")
    payload = decode_access_token(token, secret)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    user = container.db.get_user(str(payload["sub"]))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user
