"""System Overview and Board Hardware Settings endpoints for IRIV Manager."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user, require_admin_user
from app.models.schemas import (
    GenericActionResponse,
    HardwareSettingsUpdate,
    HostnameUpdateRequest,
    RtcSyncRequest,
    TimeConfigUpdateRequest,
)
from app.version import APP_VERSION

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
    oled_status = await container.oled.get_status(include_api_key=False)
    nodered_status = await container.nodered.get_status()
    wifi_nr = container.board_network.inspect_nodered_hotspot()
    nodered_enriched = {
        **nodered_status,
        "oled_conflict": bool(oled_status.get("nodered", {}).get("active_conflict", False)),
        "wifi_conflict": bool(wifi_nr.get("active_conflict", False)),
    }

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
        {
            "id": "oled",
            "name": "OLED Display",
            "enabled": bool(oled_status["config"].get("enabled", True)),
            "status": oled_status["state"],
            "summary": {
                "current_page": oled_status["current_page"],
                "driver": oled_status["driver_name"].upper(),
                "i2c_bus": oled_status["config"]["hardware"]["i2c_bus"],
                "i2c_address": oled_status["config"]["hardware"]["i2c_address"],
                "resolution": f"{oled_status['config']['hardware']['width']}x{oled_status['config']['hardware']['height']}",
                "driver_ready": oled_status["driver_ready"],
                "nodered_taken_over": oled_status["nodered"]["taken_over"],
                "nodered_conflict": oled_status["nodered"]["active_conflict"],
                "preview_data_url": oled_status["preview_data_url"],
                "preview_theme": oled_status["config"]["display"]["preview_theme"],
            },
        },
    ]

    return {
        "app": "IRIV Manager",
        "version": container.updater.get_current_info()["version"] or APP_VERSION,
        "mode": container.config.mode,
        "system": sys_info,
        "nodered_service": nodered_enriched,
        "modules": modules,
        "interfaces": cell_status["interfaces"],
        "recent_logs": container.db.list_logs(limit=6),
    }


@router.post("/power/reboot", response_model=GenericActionResponse)
async def reboot_system(
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    actor = f"{user.get('role', 'admin')}:{user.get('username', 'admin')}"
    container.db.add_log("WARNING", "SYSTEM", f"System reboot initiated via Web UI by {actor}", {"actor": actor})
    await container.oled.notify_power_action("reboot")
    res = await container.system.request_power_action(
        action="reboot",
        actor=actor,
        source="web_ui",
        delay_seconds=1.5,
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res["data"])


@router.post("/power/shutdown", response_model=GenericActionResponse)
async def shutdown_system(
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    actor = f"{user.get('role', 'admin')}:{user.get('username', 'admin')}"
    container.db.add_log("WARNING", "SYSTEM", f"System shutdown initiated via Web UI by {actor}", {"actor": actor})
    await container.oled.notify_power_action("shutdown")
    res = await container.system.request_power_action(
        action="shutdown",
        actor=actor,
        source="web_ui",
        delay_seconds=1.5,
        on_before_execute=container.oled.clear_for_shutdown,
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res["data"])


@router.get("/nodered")
async def get_nodered_service_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    svc = await container.nodered.get_status()
    oled_nr = await container.oled.get_nodered_status()
    wifi_nr = container.board_network.inspect_nodered_hotspot()
    return {
        **svc,
        "oled_conflict": bool(oled_nr.get("active_conflict", False)),
        "wifi_conflict": bool(wifi_nr.get("active_conflict", False)),
    }


@router.post("/nodered/disable", response_model=GenericActionResponse)
async def disable_nodered_service(
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    actor = str(user.get("username", "admin"))
    res = await container.nodered.disable(actor=actor)
    return GenericActionResponse(ok=res["ok"], message=res["message"], data={"status": res["status"]})


@router.post("/nodered/enable", response_model=GenericActionResponse)
async def enable_nodered_service(
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    actor = str(user.get("username", "admin"))
    oled_nr = await container.oled.get_nodered_status()
    auto_takeover = bool(oled_nr.get("auto_takeover", True))
    released_to_nodered = bool(oled_nr.get("released_to_nodered", False))
    has_enabled_oled_nodes = any(
        not m.get("disabled", False) for m in (oled_nr.get("matched_nodes") or [])
    )
    if auto_takeover and not released_to_nodered and (
        has_enabled_oled_nodes or not oled_nr.get("taken_over", False)
    ):
        await asyncio.to_thread(container.oled.nodered.takeover_sync, True)
    res = await container.nodered.enable(actor=actor)
    return GenericActionResponse(ok=res["ok"], message=res["message"], data={"status": res["status"]})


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


@router.get("/time-identity")
async def get_time_and_identity(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await asyncio.to_thread(container.system.get_time_and_identity)


@router.get("/timezones")
async def get_timezones(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    zones = await asyncio.to_thread(container.system.list_timezones)
    return {"timezones": zones}


@router.put("/hostname", response_model=GenericActionResponse)
async def update_hostname(
    body: HostnameUpdateRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await asyncio.to_thread(container.system.set_hostname, body.hostname)
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "SYSTEM",
        f"Hostname change to '{body.hostname}' by {user['username']}: {res['message']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res["data"])


@router.put("/time", response_model=GenericActionResponse)
async def update_time_config(
    body: TimeConfigUpdateRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await asyncio.to_thread(
        container.system.set_time_config,
        timezone_name=body.timezone,
        ntp_enabled=body.ntp_enabled,
        manual_time_iso=body.manual_time_iso,
    )
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "SYSTEM",
        f"Time/NTP updated (tz={body.timezone}, ntp={body.ntp_enabled}) by {user['username']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res["data"])


@router.post("/rtc/sync", response_model=GenericActionResponse)
async def sync_hardware_rtc(
    body: RtcSyncRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await asyncio.to_thread(container.system.sync_rtc, body.direction)
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "SYSTEM",
        f"Hardware RTC sync ({body.direction}) by {user['username']}: {res['message']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res["data"])
