"""Linux Network Interface, Multi-WAN Priority, Static Routes, DHCP Router, Wi-Fi AP/Client,
Node-RED Takeover, Static IP, and Quectel USB Mode endpoints.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import (
    GenericActionResponse,
    InterfaceConfigUpdate,
    NetworkConfigUpdate,
    StaticRouteCreate,
    UsbModeRequest,
    WanPriorityUpdate,
    WifiConfigUpdate,
)

router = APIRouter(prefix="/api/cellular/network", tags=["cellular-network"])

_IFACE_RE = re.compile(r"^[a-zA-Z0-9._-]{2,32}$")


def _extract_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for") or ""
    if xff:
        return xff.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return ""


def _sync_legacy_routing_to_board_config(container: AppContainer, cfg: dict[str, Any]) -> None:
    """Keep board_network.wan_priority aligned when legacy /config endpoint updates routing_mode."""
    bcfg = container.board_network.get_config()
    wp = list(bcfg.get("wan_priority", []))
    mode = cfg.get("routing_mode", "eth_primary")
    eth_iface = cfg.get("eth_interface", "eth0")

    if mode == "cellular_primary":
        cell_items = [i for i in wp if i["interface"] == "cellular"]
        other_items = [i for i in wp if i["interface"] != "cellular"]
        if cell_items:
            cell_items[0]["enabled"] = True
            bcfg["wan_priority"] = cell_items + other_items
        bcfg["use_custom_metrics"] = False
    elif mode == "eth_primary":
        eth_items = [i for i in wp if i["interface"] == eth_iface]
        other_items = [i for i in wp if i["interface"] != eth_iface]
        if eth_items:
            eth_items[0]["enabled"] = True
            bcfg["wan_priority"] = eth_items + other_items
        bcfg["use_custom_metrics"] = False
    elif mode == "custom":
        for item in wp:
            if item["interface"] == eth_iface:
                item["custom_metric"] = int(cfg.get("eth_metric", 100))
            elif item["interface"] == "cellular":
                item["custom_metric"] = int(cfg.get("cellular_metric", 400))
        bcfg["wan_priority"] = wp
        bcfg["use_custom_metrics"] = True

    container.board_network.save_config(bcfg)


@router.get("")
async def get_network_state(
    request: Request,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    usb_mode = await container.modem.driver.get_usb_mode()
    hint = usb_mode if usb_mode not in ("", "UNKNOWN") else None
    cfg, detected = container.modem.sync_network_interface(usb_mode_hint=hint)
    if (not usb_mode or usb_mode == "UNKNOWN") and detected and detected.get("mode"):
        usb_mode = detected["mode"]
    interfaces = await container.network.get_interfaces(cfg)
    routes = await container.network.get_routes(cfg)
    board_cfg = container.board_network.get_config()
    wan_plan = container.board_network.compute_wan_metrics(board_cfg)
    nodered_hotspot = container.board_network.inspect_nodered_hotspot()
    dhcp_leases = await container.board_network.get_dhcp_leases()

    client_ip = _extract_client_ip(request)
    client_iface = container.board_network.detect_client_interface(client_ip, interfaces)
    wifi_iface = board_cfg.get("wifi", {}).get("interface", "wlan0")
    wifi_available = container.board_network.has_wifi_hardware(wifi_iface)

    return {
        "backend": container.network.backend_name,
        "config": cfg,
        "usb_mode": usb_mode,
        "detected_device": detected,
        "interfaces": interfaces,
        "routes": routes,
        "board_network": board_cfg,
        "wan_plan": wan_plan,
        "wifi_available": wifi_available,
        "nodered_hotspot": nodered_hotspot,
        "dhcp_leases": dhcp_leases,
        "client_ip": client_ip,
        "client_interface": client_iface,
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
    _sync_legacy_routing_to_board_config(container, cfg)
    active_profile = container.db.get_active_profile()
    usb_mode = await container.modem.driver.get_usb_mode()
    hint = usb_mode if usb_mode not in ("", "UNKNOWN") else None

    result = await container.network.apply_network_config(
        cfg,
        profile=active_profile,
        usb_mode_hint=hint,
    )
    if result.get("interface") and result["interface"] != cfg["cellular_interface"]:
        cfg["cellular_interface"] = result["interface"]
        container.db.set_setting("network", cfg)

    container.db.add_log(
        "INFO" if result["ok"] else "ERROR",
        "NETWORK",
        result["message"],
        {
            "interface": cfg["cellular_interface"],
            "mode": result.get("mode", hint or "UNKNOWN"),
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
    # Reset watchdog escalation so USB re-enumeration does not trigger immediate hard resets
    container.watchdog.consecutive_failures = 0
    container.watchdog.recovery_stage = 0
    return GenericActionResponse(
        ok=True,
        message=f"USB network mode switched to {body.mode}" + (" (modem rebooted)" if res["rebooted"] else ""),
        data=res,
    )


# ── Multi-WAN Priority & Static Routes ────────────────────────────────────────
@router.put("/wan-priority", response_model=GenericActionResponse)
async def update_wan_priority(
    body: WanPriorityUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.apply_wan_priority(
        wan_priority=[item.model_dump() for item in body.wan_priority],
        use_custom_metrics=body.use_custom_metrics,
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.post("/static-routes", response_model=GenericActionResponse)
async def create_static_route(
    body: StaticRouteCreate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.add_static_route(body.model_dump())
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.delete("/static-routes/{route_id}", response_model=GenericActionResponse)
async def remove_static_route(
    route_id: str,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.delete_static_route(route_id)
    if not res["ok"] and "not found" in res["message"].lower():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res["message"])
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


# ── Per-Interface Ethernet Config & DHCP Server ───────────────────────────────
@router.put("/interfaces/{iface}", response_model=GenericActionResponse)
async def update_interface_config(
    iface: str,
    body: InterfaceConfigUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    if not _IFACE_RE.match(iface):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid interface name")
    res = await container.board_network.apply_interface_config(iface, body.model_dump(exclude_none=True))
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.get("/dhcp-leases")
async def get_dhcp_leases(
    interface: str | None = None,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    leases = await container.board_network.get_dhcp_leases(interface=interface)
    return {"leases": leases}


# ── Wi-Fi (wlan0) 3-Mode Manager & Node-RED Takeover ──────────────────────────
@router.get("/wifi/scan")
async def scan_wifi(
    interface: str = "wlan0",
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    if not _IFACE_RE.match(interface):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid interface name")
    networks = await container.board_network.scan_wifi_networks(iface=interface)
    return {"interface": interface, "networks": networks}


@router.put("/wifi", response_model=GenericActionResponse)
async def update_wifi(
    body: WifiConfigUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.apply_wifi_config(body.model_dump(exclude_none=True))
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.post("/wifi/takeover-nodered", response_model=GenericActionResponse)
async def takeover_nodered_hotspot(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.takeover_nodered_hotspot()
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)


@router.post("/wifi/restore-nodered", response_model=GenericActionResponse)
async def restore_nodered_hotspot(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.board_network.restore_nodered_hotspot()
    return GenericActionResponse(ok=res["ok"], message=res["message"], data=res)
