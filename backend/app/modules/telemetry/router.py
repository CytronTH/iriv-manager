"""Telemetry History & Monthly SIM Data Quota endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import AppContainer, get_container, get_current_user, require_admin_user
from app.models.schemas import GenericActionResponse, TelemetryQuotaUpdate

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


@router.get("/history")
async def get_telemetry_history(
    range: Literal["24h", "7d", "30d"] = Query(default="24h"),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.telemetry.get_history(range_key=range)


@router.get("/quota")
async def get_sim_quota(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.telemetry.get_quota_status()


@router.put("/quota", response_model=GenericActionResponse)
async def update_sim_quota(
    body: TelemetryQuotaUpdate,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    cfg = container.telemetry.update_config(body.model_dump())
    container.db.add_log(
        "INFO",
        "TELEMETRY",
        f"Updated SIM data quota settings (enabled={cfg['quota_enabled']}, cap={cfg['quota_gb']}GB) by {user['username']}",
    )
    return GenericActionResponse(
        ok=True,
        message="Telemetry & SIM data quota settings saved",
        data=container.telemetry.get_quota_status(),
    )


@router.post("/quota/reset", response_model=GenericActionResponse)
async def reset_sim_quota(
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    status_data = container.telemetry.reset_current_quota()
    container.db.add_log(
        "INFO",
        "TELEMETRY",
        f"Reset monthly SIM data usage counter ({status_data['billing_cycle']}) by {user['username']}",
    )
    return GenericActionResponse(
        ok=True,
        message="Monthly SIM data usage counter reset to 0",
        data=status_data,
    )
