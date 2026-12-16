"""APN & Fixed IP Profile CRUD and Apply endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import AppContainer, get_container, get_current_user
from app.models.schemas import (
    ApnProfileCreate,
    ApnProfileOut,
    ApnProfileUpdate,
    GenericActionResponse,
    ProfileApplyResponse,
)

router = APIRouter(prefix="/api/cellular/profiles", tags=["cellular-profiles"])


@router.get("", response_model=list[ApnProfileOut])
async def list_profiles(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[dict[str, Any]]:
    return container.db.list_profiles()


@router.post("", response_model=ApnProfileOut, status_code=status.HTTP_201_CREATED)
async def create_profile(
    body: ApnProfileCreate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    created = container.db.create_profile(body.model_dump())
    container.db.add_log("INFO", "MODEM", f"Created APN profile '{created['name']}' (APN={created['apn']})")
    return created


@router.put("/{profile_id}", response_model=ApnProfileOut)
async def update_profile(
    profile_id: int,
    body: ApnProfileUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    updated = container.db.update_profile(profile_id, body.model_dump())
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")
    container.db.add_log("INFO", "MODEM", f"Updated APN profile '{updated['name']}' (APN={updated['apn']})")
    return updated


@router.delete("/{profile_id}", response_model=GenericActionResponse)
async def delete_profile(
    profile_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    existing = container.db.get_profile(profile_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")
    if existing["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the currently active profile. Activate another profile first.",
        )
    container.db.delete_profile(profile_id)
    container.db.add_log("INFO", "MODEM", f"Deleted APN profile '{existing['name']}'")
    return GenericActionResponse(ok=True, message="Profile deleted")


@router.post("/{profile_id}/apply", response_model=ProfileApplyResponse)
async def apply_profile(
    profile_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    if container.db.get_profile(profile_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")
    return await container.modem.apply_profile(profile_id)
