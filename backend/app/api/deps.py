"""Shared FastAPI dependencies and application container."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.config import AppConfig
from app.core.security import COOKIE_NAME, LoginRateLimiter, decode_access_token
from app.database import Database
from app.modules.backup.backup_service import BackupService
from app.modules.cellular.board_network_service import BoardNetworkService
from app.modules.cellular.gpio_power import GpioPowerController
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter
from app.modules.cellular.watchdog_service import WatchdogService
from app.modules.notifications.notification_service import NotificationService
from app.modules.oled.oled_service import OledService
from app.modules.remote.terminal_service import WebTerminalManager
from app.modules.remote.tunnel_service import CloudflareTunnelService
from app.modules.services.docker_manager import DockerManager
from app.modules.services.service_manager import SystemdServiceManager
from app.modules.system.nodered_service import NodeRedServiceManager
from app.modules.system.system_service import SystemService
from app.modules.telemetry.telemetry_service import TelemetryService
from app.modules.updater.updater_service import UpdaterService


@dataclass
class AppContainer:
    config: AppConfig
    db: Database
    system: SystemService
    nodered: NodeRedServiceManager
    network: NetworkManagerAdapter
    board_network: BoardNetworkService
    gpio: GpioPowerController
    modem: ModemService
    watchdog: WatchdogService
    tunnel: CloudflareTunnelService
    terminal: WebTerminalManager
    updater: UpdaterService
    oled: OledService
    telemetry: TelemetryService
    notifications: NotificationService
    backup: BackupService
    services: SystemdServiceManager
    docker: DockerManager
    rate_limiter: LoginRateLimiter


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def authenticate_token(token: str | None, container: AppContainer) -> dict[str, Any] | None:
    """Validate a JWT session token for either admin or active temporary support session."""
    if not token:
        return None

    secret = container.db.get_setting("jwt_secret")
    payload = decode_access_token(token, secret)
    if not payload or "sub" not in payload:
        return None

    role = str(payload.get("role", "admin"))
    if role == "support":
        sid = payload.get("sid")
        if not container.tunnel.is_support_session_valid(str(sid) if sid else None):
            return None
        return {
            "username": str(payload["sub"]),
            "role": "support",
            "must_change_password": False,
            "support_session_id": str(sid),
        }

    user = container.db.get_user(str(payload["sub"]))
    if user is None:
        return None
    user["role"] = "admin"
    user["support_session_id"] = None
    return user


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

    user = authenticate_token(token, container)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )
    return user


def require_admin_user(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if user.get("role", "admin") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required for this action",
        )
    return user
