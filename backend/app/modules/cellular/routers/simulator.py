"""Hardware Simulator control endpoints (active only when running in mock mode)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.modules.cellular.drivers.mock_modem import MockATTransport
from app.models.schemas import SimulatorUpdateRequest

router = APIRouter(prefix="/api/cellular/simulator", tags=["cellular-simulator"])


@router.get("")
async def get_simulator_state(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    if container.config.mode != "mock" or not isinstance(container.modem.transport, MockATTransport):
        return {"enabled": False}
    return {
        "enabled": True,
        "state": container.modem.transport.get_simulator_state(),
    }


@router.post("")
async def update_simulator_state(
    body: SimulatorUpdateRequest,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    if container.config.mode != "mock":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulator is disabled in hardware mode",
        )
    state = container.modem.update_simulator(body.model_dump(exclude_none=True))
    return {"enabled": True, "state": state}
