"""Interactive AT Command Console and Network Diagnostics (Ping / DNS) endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import ATCommandRequest, DnsTestRequest, PingTestRequest

router = APIRouter(prefix="/api/cellular/console", tags=["cellular-console"])


@router.post("/at")
async def execute_at_command(
    body: ATCommandRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    resp = await container.modem.send_console_at(body.command, timeout=body.timeout)
    return {
        "command": resp.command,
        "ok": resp.ok,
        "lines": resp.lines,
        "raw": resp.raw,
        "error": resp.error,
        "duration_ms": resp.duration_ms,
    }


@router.post("/ping")
async def run_ping_test(
    body: PingTestRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    net_cfg, _ = container.modem.sync_network_interface()
    iface = body.interface if body.interface is not None else net_cfg.get("cellular_interface", "usb0")
    res = await container.network.ping_check(
        target=body.target,
        count=body.count,
        timeout=4,
        interface=iface or None,
    )
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "NETWORK",
        f"Diagnostic ping to {body.target} ({res['received']}/{res['transmitted']} ok)",
        {"target": body.target, "interface": iface, "avg_ms": res["avg_ms"]},
    )
    return res


@router.post("/dns")
async def run_dns_test(
    body: DnsTestRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    res = await container.network.dns_lookup(body.hostname)
    return res
