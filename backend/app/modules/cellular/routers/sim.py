"""SIM PIN unlock, lock/unlock toggle, and PIN change endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import (
    GenericActionResponse,
    SimChangePinRequest,
    SimPinLockRequest,
    SimUnlockRequest,
)

router = APIRouter(prefix="/api/cellular/sim", tags=["cellular-sim"])


@router.post("/unlock", response_model=GenericActionResponse)
async def unlock_sim(
    body: SimUnlockRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    resp = await container.modem.unlock_sim(body.pin)
    if not resp.ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=resp.error or "Failed to unlock SIM PIN",
        )
    return GenericActionResponse(ok=True, message="SIM unlocked successfully")


@router.post("/pin-lock", response_model=GenericActionResponse)
async def set_pin_lock(
    body: SimPinLockRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    resp = await container.modem.set_sim_pin_lock(body.enabled, body.pin)
    if not resp.ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=resp.error or "Failed to update SIM PIN lock",
        )
    return GenericActionResponse(
        ok=True,
        message="SIM PIN lock enabled" if body.enabled else "SIM PIN lock disabled",
    )


@router.post("/change-pin", response_model=GenericActionResponse)
async def change_pin(
    body: SimChangePinRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    resp = await container.modem.change_sim_pin(body.old_pin, body.new_pin)
    if not resp.ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=resp.error or "Failed to change SIM PIN",
        )
    return GenericActionResponse(ok=True, message="SIM PIN changed successfully")
