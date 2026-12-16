"""Hardware, Serial Port, Driver, and IRIV GPIO 6 settings endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse, HardwareSettingsUpdate

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/hardware")
async def get_hardware_settings(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    hw = container.db.get_setting("hardware", {})
    return {
        "mode": container.config.mode,
        "hardware": hw,
        "active_port": container.modem.transport.port_name,
        "active_driver": container.modem.driver.driver_name,
        "detected_ports": container.modem.list_available_ports(),
    }


@router.put("/hardware", response_model=GenericActionResponse)
async def update_hardware_settings(
    body: HardwareSettingsUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    hw = body.model_dump()
    await container.modem.reconfigure_hardware(hw)
    return GenericActionResponse(ok=True, message="Hardware settings updated", data=hw)
