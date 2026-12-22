"""Config Backup, Restore & Clone Profile API endpoints (Admin-only)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppContainer, get_container, require_admin_user
from app.models.schemas import (
    BackupExportRequest,
    BackupPreviewRequest,
    BackupRestoreRequest,
    GenericActionResponse,
)

router = APIRouter(prefix="/api/backup", tags=["backup"])


@router.post("/export")
async def export_config(
    body: BackupExportRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        bundle = await asyncio.to_thread(
            container.backup.export_backup,
            mode=body.mode,
            passphrase=body.passphrase,
            include_sections=body.include_sections,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    container.db.add_log(
        "INFO",
        "BACKUP",
        f"Exported config bundle (mode={body.mode}) by {user['username']}",
        {"mode": body.mode, "sections": bundle.get("sections", [])},
    )
    return {"ok": True, "bundle": bundle}


@router.post("/preview")
async def preview_config_restore(
    body: BackupPreviewRequest,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(container.backup.preview_restore, body.bundle, body.passphrase)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/restore", response_model=GenericActionResponse)
async def restore_config(
    body: BackupRestoreRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        res = await asyncio.to_thread(
            container.backup.apply_restore,
            body.bundle,
            passphrase=body.passphrase,
            sections=body.sections,
            actor=str(user.get("username", "admin")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # Re-sync runtime adapters cleanly
    net_cfg = container.db.get_setting("network", {})
    container.network.sync_config(net_cfg)
    if "oled" in res["applied_sections"]:
        await container.oled.render_once()

    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)
