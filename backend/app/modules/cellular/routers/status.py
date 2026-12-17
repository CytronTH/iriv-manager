"""Dashboard status and quick modem power/connection control endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse

router = APIRouter(prefix="/api/cellular", tags=["cellular-status"])


@router.get("/status")
async def get_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    status_data = await container.modem.get_full_status()
    status_data["watchdog"] = container.watchdog.get_status()
    status_data["recent_logs"] = container.db.list_logs(limit=8)
    return status_data


@router.post("/connect", response_model=GenericActionResponse)
async def reconnect_active_profile(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    active = container.db.get_active_profile()
    if active:
        res = await container.modem.apply_profile(active["id"])
        return GenericActionResponse(
            ok=res["ok"],
            message="Connected with active profile" if res["ok"] else "Failed to apply active profile",
            data=res,
        )
    ok = await container.modem.driver.reactivate_pdp()
    if container.modem.mode == "hardware":
        net_res = await container.modem.ensure_data_connection(force_reconnect=True)
        ok = ok and bool(net_res.get("ok"))
        return GenericActionResponse(
            ok=ok,
            message=net_res.get("message") or ("Connected" if ok else "Connection failed"),
            data=net_res,
        )
    return GenericActionResponse(ok=ok, message="PDP reactivated" if ok else "PDP reactivation failed")


@router.post("/reboot", response_model=GenericActionResponse)
async def soft_reboot_modem(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    remaining = container.modem.get_soft_reboot_cooldown_remaining()
    if remaining > 0:
        return GenericActionResponse(
            ok=False,
            message=f"Modem is rebooting, please wait {remaining}s before retrying",
            data={"cooldown_remaining": remaining},
        )
    resp = await container.modem.soft_reboot()
    return GenericActionResponse(
        ok=resp.ok,
        message="Modem soft reboot triggered (AT+CFUN=1,1)" if resp.ok else (resp.error or "Soft reboot failed"),
        data={"cooldown_remaining": container.modem.get_soft_reboot_cooldown_remaining()},
    )


@router.post("/hard-reset", response_model=GenericActionResponse)
async def hard_reset_modem(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    result = await container.modem.hard_reset_gpio()
    return GenericActionResponse(
        ok=result["ok"],
        message=result["message"],
        data=result,
    )
