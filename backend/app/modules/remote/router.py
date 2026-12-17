"""Remote Support API & WebSocket Terminal endpoints (/api/remote/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, status

from app.api.deps import (
    AppContainer,
    authenticate_token,
    get_container,
    get_current_user,
    require_admin_user,
)
from app.core.security import COOKIE_NAME
from app.models.schemas import (
    GenericActionResponse,
    RemoteConfigUpdate,
    TunnelExtendRequest,
    TunnelStartRequest,
)

router = APIRouter(prefix="/api/remote", tags=["remote"])


@router.get("/status")
async def get_remote_status(
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    include_passcode = user.get("role", "admin") == "admin"
    data = container.tunnel.get_status(include_passcode=include_passcode)
    data["active_terminals"] = container.terminal.active_count
    data["hostname"] = container.system.get_system_info().get("hostname", "iriv-picontrol")
    return data


@router.post("/tunnel/start")
async def start_tunnel(
    body: TunnelStartRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        st = await container.tunnel.start(
            tunnel_mode=body.mode,
            duration_minutes=body.duration_minutes,
            enable_support_passcode=body.enable_support_passcode,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    st["active_terminals"] = container.terminal.active_count
    st["hostname"] = container.system.get_system_info().get("hostname", "iriv-picontrol")
    return st


@router.post("/tunnel/stop")
async def stop_tunnel(
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    st = await container.tunnel.stop(reason=f"Stopped by {user['username']}")
    st["active_terminals"] = container.terminal.active_count
    st["hostname"] = container.system.get_system_info().get("hostname", "iriv-picontrol")
    return st


@router.post("/tunnel/extend")
async def extend_tunnel(
    body: TunnelExtendRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        st = await container.tunnel.extend(extra_minutes=body.extra_minutes)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    st["active_terminals"] = container.terminal.active_count
    st["hostname"] = container.system.get_system_info().get("hostname", "iriv-picontrol")
    return st


@router.put("/config", response_model=GenericActionResponse)
async def update_remote_config(
    body: RemoteConfigUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    container.tunnel.update_config(
        default_duration_minutes=body.default_duration_minutes,
        default_enable_support_passcode=body.default_enable_support_passcode,
        named_tunnel_token=body.named_tunnel_token,
        named_hostname_hint=body.named_hostname_hint,
    )
    return GenericActionResponse(ok=True, message="Remote Support configuration saved")


@router.delete("/config/token", response_model=GenericActionResponse)
async def clear_named_token(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    container.tunnel.clear_named_token()
    return GenericActionResponse(ok=True, message="Cloudflare Named Tunnel token removed")


@router.websocket("/terminal/ws")
async def terminal_websocket(websocket: WebSocket) -> None:
    container: AppContainer = websocket.app.state.container
    token = websocket.cookies.get(COOKIE_NAME)
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

    user = authenticate_token(token, container)
    if user is None:
        await websocket.close(code=4401, reason="Authentication required")
        return

    await container.terminal.handle_websocket(
        websocket,
        username=user["username"],
        role=user.get("role", "admin"),
        support_session_id=user.get("support_session_id"),
    )
