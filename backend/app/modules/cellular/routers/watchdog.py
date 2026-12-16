"""Auto-Reconnect Watchdog configuration, live status, event logs, and diagnostic bundle export."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse, WatchdogConfigUpdate

router = APIRouter(prefix="/api/cellular/watchdog", tags=["cellular-watchdog"])


@router.get("")
async def get_watchdog_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.watchdog.get_status()


@router.put("/config", response_model=GenericActionResponse)
async def update_watchdog_config(
    body: WatchdogConfigUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    cfg = body.model_dump()
    container.db.set_setting("watchdog", cfg)
    container.db.add_log("INFO", "WATCHDOG", "Updated watchdog configuration", cfg)
    return GenericActionResponse(ok=True, message="Watchdog configuration saved", data=cfg)


@router.post("/check-now")
async def run_watchdog_check_now(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.watchdog.run_check_once()


@router.get("/logs")
async def list_event_logs(
    limit: int = Query(default=100, ge=1, le=500),
    category: str | None = Query(default=None),
    level: str | None = Query(default=None),
    search: str | None = Query(default=None),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    logs = container.db.list_logs(limit=limit, category=category, level=level, search=search)
    return {"logs": logs, "count": len(logs)}


@router.delete("/logs", response_model=GenericActionResponse)
async def clear_event_logs(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    container.db.clear_logs()
    container.db.add_log("INFO", "WATCHDOG", "Event logs cleared by administrator")
    return GenericActionResponse(ok=True, message="Logs cleared")


@router.get("/diagnostics-export")
async def export_diagnostics(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    status_snapshot = await container.modem.get_full_status()
    profiles = container.db.list_profiles()
    # Redact secrets before export
    sanitized_profiles = [{**p, "password": "***" if p.get("password") else ""} for p in profiles]
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "app": "IRIV Manager",
        "module": "Cellular Manager",
        "mode": container.config.mode,
        "status": status_snapshot,
        "hardware_settings": container.db.get_setting("hardware", {}),
        "network_settings": container.db.get_setting("network", {}),
        "watchdog": container.watchdog.get_status(),
        "profiles": sanitized_profiles,
        "logs": container.db.list_logs(limit=250),
    }
