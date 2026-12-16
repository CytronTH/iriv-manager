"""Dashboard status and quick modem power/connection control endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import GenericActionResponse

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/health")
async def health(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    return {"status": "ok", "mode": container.config.mode}


@router.get("/status")
async def get_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    status_data = await container.modem.get_full_status()
    status_data["watchdog"] = container.watchdog.get_status()
    status_data["recent_logs"] = container.db.list_logs(limit=8)
    return status_data


@router.post("/modem/connect", response_model=GenericActionResponse)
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
    return GenericActionResponse(ok=ok, message="PDP reactivated" if ok else "PDP reactivation failed")


@router.post("/modem/reboot", response_model=GenericActionResponse)
async def soft_reboot_modem(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    resp = await container.modem.soft_reboot()
    return GenericActionResponse(
        ok=resp.ok,
        message="Modem soft reboot triggered (AT+CFUN=1,1)" if resp.ok else (resp.error or "Soft reboot failed"),
    )


@router.post("/modem/hard-reset", response_model=GenericActionResponse)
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
