"""Shared FastAPI dependencies and application container."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.config import AppConfig
from app.core.security import COOKIE_NAME, LoginRateLimiter, decode_access_token
from app.database import Database
from app.modules.cellular.gpio_power import GpioPowerController
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.watchdog_service import WatchdogService
from app.modules.system.system_service import SystemService


@dataclass
class AppContainer:
    config: AppConfig
    db: Database
    system: SystemService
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
