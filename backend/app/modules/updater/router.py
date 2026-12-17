"""Web Auto-Updater API endpoints (/api/updater/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import AppContainer, get_container, get_current_user, require_admin_user
from app.models.schemas import (
    GenericActionResponse,
    UpdaterApplyRequest,
    UpdaterConfigUpdate,
    UpdaterRollbackRequest,
)

router = APIRouter(prefix="/api/updater", tags=["updater"])


@router.get("/status")
async def get_updater_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.updater.get_status()


@router.post("/check")
async def check_updates_now(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.updater.check_for_updates(force=True)


@router.put("/config", response_model=GenericActionResponse)
async def update_updater_config(
    body: UpdaterConfigUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        cfg = container.updater.update_config(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return GenericActionResponse(ok=True, message="Auto-update configuration saved", data=cfg)


@router.post("/apply")
async def apply_update_now(
    body: UpdaterApplyRequest | None = None,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    force = bool(body.force) if body else False
    try:
        return await container.updater.apply_update(force=force, triggered_by="admin")
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/rollback")
async def rollback_version(
    body: UpdaterRollbackRequest,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        return await container.updater.rollback(
            backup_id=body.backup_id,
            restore_db=body.restore_db,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/logs")
async def get_updater_logs(
    tail: int = Query(default=200, ge=10, le=1000),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    lines = container.updater.get_logs(tail=tail)
    return {"lines": lines, "count": len(lines)}
