"""Linux Network Interface, Static IP, USB Mode, and Failover Routing endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse, NetworkConfigUpdate, UsbModeRequest

router = APIRouter(prefix="/api/cellular/network", tags=["cellular-network"])


@router.get("")
async def get_network_state(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    cfg = container.db.get_setting("network", {})
    interfaces = await container.network.get_interfaces(cfg)
    routes = await container.network.get_routes(cfg)
    usb_mode = await container.modem.driver.get_usb_mode()
    return {
        "backend": container.network.backend_name,
        "config": cfg,
        "usb_mode": usb_mode,
        "interfaces": interfaces,
        "routes": routes,
    }


@router.put("/config", response_model=GenericActionResponse)
async def update_network_config(
    body: NetworkConfigUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    if body.ip_mode == "static" and not body.static_ip:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Static IP address is required when IP mode is 'static'",
        )

    cfg = body.model_dump()
    container.db.set_setting("network", cfg)
    result = await container.network.apply_network_config(cfg)
    container.db.add_log(
        "INFO" if result["ok"] else "ERROR",
        "NETWORK",
        result["message"],
        {
            "interface": cfg["cellular_interface"],
            "ip_mode": cfg["ip_mode"],
            "static_ip": cfg["static_ip"],
            "routing_mode": cfg["routing_mode"],
        },
    )
    return GenericActionResponse(ok=result["ok"], message=result["message"], data=result)


@router.post("/usb-mode", response_model=GenericActionResponse)
async def set_usb_mode(
    body: UsbModeRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.modem.set_usb_mode(body.mode, reboot_now=body.reboot_now)
    if not res["ok"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.get("error") or "Failed to switch USB network mode",
        )
    return GenericActionResponse(
        ok=True,
        message=f"USB network mode switched to {body.mode}" + (" (modem rebooted)" if res["rebooted"] else ""),
        data=res,
    )
