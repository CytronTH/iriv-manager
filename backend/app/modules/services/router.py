"""Systemd Service Manager, Live System Logs (journalctl) & Docker Container API endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import PlainTextResponse

from app.api.deps import (
    AppContainer,
    authenticate_token,
    get_container,
    get_current_user,
    require_admin_user,
)
from app.core.security import COOKIE_NAME
from app.models.schemas import GenericActionResponse, ServicePinRequest

router = APIRouter(prefix="/api/services", tags=["services"])


@router.get("/units")
async def list_systemd_units(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    units = await asyncio.to_thread(container.services.list_units)
    return {"units": units, "pinned_units": container.services.get_pinned_units()}


@router.post("/units/pin", response_model=GenericActionResponse)
async def pin_systemd_unit(
    body: ServicePinRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        pinned = container.services.pin_unit(body.unit)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.db.add_log("INFO", "SERVICES", f"Pinned systemd unit '{body.unit}' by {user['username']}")
    return GenericActionResponse(ok=True, message=f"Pinned service {body.unit}", data={"pinned_units": pinned})


@router.delete("/units/pin/{unit}", response_model=GenericActionResponse)
async def unpin_systemd_unit(
    unit: str,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        pinned = container.services.unpin_unit(unit)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.db.add_log("INFO", "SERVICES", f"Unpinned systemd unit '{unit}' by {user['username']}")
    return GenericActionResponse(ok=True, message=f"Unpinned service {unit}", data={"pinned_units": pinned})


@router.post("/units/{unit}/{action}", response_model=GenericActionResponse)
async def control_systemd_unit(
    unit: str,
    action: str,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        res = await asyncio.to_thread(container.services.control_unit, unit, action)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "SERVICES",
        f"Systemd '{action}' on '{unit}' by {user['username']}: {res['message']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.get("/logs")
async def get_system_logs(
    unit: str = Query(default="all"),
    priority: str = Query(default="all"),
    lines: int = Query(default=150, ge=10, le=1000),
    search: str = Query(default=""),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    entries = await asyncio.to_thread(
        container.services.get_logs,
        unit=unit,
        priority=priority,
        lines=lines,
        search=search,
    )
    return {"entries": entries, "count": len(entries)}


@router.get("/logs/download")
async def download_system_logs(
    unit: str = Query(default="all"),
    priority: str = Query(default="all"),
    lines: int = Query(default=500, ge=10, le=1000),
    search: str = Query(default=""),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> PlainTextResponse:
    entries = await asyncio.to_thread(
        container.services.get_logs,
        unit=unit,
        priority=priority,
        lines=lines,
        search=search,
    )
    text = "\n".join(
        f"{e['timestamp']} [{e['priority']}] {e['unit']}: {e['message']}"
        for e in entries
    )
    safe_name = "iriv-journal.log" if unit == "all" else f"{unit.replace('/', '_')}.log"
    return PlainTextResponse(
        content=text + "\n",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.websocket("/logs/ws")
async def stream_system_logs_ws(
    websocket: WebSocket,
    unit: str = Query(default="all"),
) -> None:
    container: AppContainer = websocket.app.state.container
    token = websocket.cookies.get(COOKIE_NAME)
    user = authenticate_token(token, container)
    if user is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    try:
        async for entry in container.services.stream_logs(unit=unit):
            await websocket.send_json(entry)
    except WebSocketDisconnect:
        return
    except Exception:
        return


@router.get("/docker")
async def get_docker_overview(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await asyncio.to_thread(container.docker.get_overview)


@router.post("/docker/{container_id}/{action}", response_model=GenericActionResponse)
async def control_docker_container(
    container_id: str,
    action: str,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        res = await asyncio.to_thread(container.docker.control_container, container_id, action)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "DOCKER",
        f"Docker '{action}' on '{container_id}' by {user['username']}: {res['message']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.get("/docker/{container_id}/logs")
async def get_docker_logs(
    container_id: str,
    tail: int = Query(default=200, ge=10, le=1000),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(container.docker.get_container_logs, container_id, tail)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
