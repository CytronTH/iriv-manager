"""System Overview and Board Hardware Settings endpoints for IRIV Manager."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse, HardwareSettingsUpdate

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/overview")
async def get_system_overview(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    sys_info = container.system.get_system_info()
    cell_status = await container.modem.get_full_status()
    wd_status = container.watchdog.get_status()
    remote_status = container.tunnel.get_status(include_passcode=False)

    modules = [
        {
            "id": "cellular",
            "name": "Cellular Manager",
            "enabled": True,
            "status": cell_status["connection_state"],
            "summary": {
                "cellular_ip": cell_status["cellular_ip"],
                "carrier": cell_status["network_registration"]["operator"],
                "rat": cell_status["signal"]["rat"],
                "band": cell_status["signal"]["band"],
                "signal_quality": cell_status["signal"]["quality"],
                "rsrp": cell_status["signal"]["rsrp"],
                "active_apn": cell_status["active_profile"]["apn"] if cell_status["active_profile"] else "",
                "active_profile_name": cell_status["active_profile"]["name"] if cell_status["active_profile"] else "",
                "sim_state": cell_status["sim"]["state"],
                "modem_model": cell_status["modem"]["model"],
                "watchdog_enabled": wd_status["enabled"],
                "watchdog_action": wd_status["last_action"],
            },
        },
        {
            "id": "remote",
            "name": "Remote Support",
            "enabled": True,
            "status": remote_status["state"].upper(),
            "summary": {
                "tunnel_state": remote_status["state"],
                "tunnel_mode": remote_status["mode"],
                "public_url": remote_status["public_url"],
                "remaining_seconds": remote_status["remaining_seconds"],
                "cloudflared_installed": remote_status["cloudflared_installed"],
                "active_terminals": container.terminal.active_count,
            },
        },
    ]

    return {
        "app": "IRIV Manager",
        "version": "1.0.0",
        "mode": container.config.mode,
        "system": sys_info,
        "modules": modules,
        "interfaces": cell_status["interfaces"],
        "recent_logs": container.db.list_logs(limit=6),
    }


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
