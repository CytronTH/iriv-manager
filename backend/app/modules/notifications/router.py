"""Unified Notification Channels, Delivery Queue & 4G SMS API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import AppContainer, get_container, get_current_user, require_admin_user
from app.models.schemas import (
    GenericActionResponse,
    NotificationChannelCreate,
    NotificationChannelUpdate,
    SmsRemoteConfigUpdate,
    SmsSendRequest,
    SmsSimulateInboundRequest,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/channels")
async def list_channels(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return {"channels": container.notifications.list_channels(mask_secrets=True)}


@router.post("/channels", status_code=status.HTTP_201_CREATED)
async def create_channel(
    body: NotificationChannelCreate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    ch = container.notifications.create_channel(body.model_dump())
    return {"ok": True, "channel": ch}


@router.put("/channels/{channel_id}")
async def update_channel(
    channel_id: int,
    body: NotificationChannelUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    updated = container.notifications.update_channel(channel_id, body.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification channel not found")
    return {"ok": True, "channel": updated}


@router.delete("/channels/{channel_id}", response_model=GenericActionResponse)
async def delete_channel(
    channel_id: int,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    ok = container.notifications.delete_channel(channel_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification channel not found")
    return GenericActionResponse(ok=True, message="Notification channel deleted")


@router.post("/channels/{channel_id}/test", response_model=GenericActionResponse)
async def test_channel(
    channel_id: int,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.notifications.test_channel(channel_id)
    return GenericActionResponse(ok=res["ok"], message=res["message"])


@router.get("/queue")
async def list_queue(
    limit: int = Query(default=100, ge=1, le=500),
    status_filter: str = Query(default="all", alias="status"),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    items = container.db.list_notification_queue(limit=limit, status=status_filter)
    return {"items": items}


@router.post("/queue/retry", response_model=GenericActionResponse)
async def retry_queue(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.notifications.retry_failed_now()
    return GenericActionResponse(
        ok=True,
        message=f"Retried {res['processed_count']} queued notification(s)",
        data=res,
    )


@router.get("/sms/config")
async def get_sms_config(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return {"config": container.notifications.get_sms_remote_config(mask_pin=True), "mode": container.config.mode}


@router.put("/sms/config", response_model=GenericActionResponse)
async def update_sms_config(
    body: SmsRemoteConfigUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    cfg = container.notifications.update_sms_remote_config(body.model_dump())
    return GenericActionResponse(ok=True, message="4G SMS Remote Command settings saved", data={"config": cfg})


@router.get("/sms/messages")
async def list_sms_messages(
    limit: int = Query(default=100, ge=1, le=500),
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return {"messages": container.db.list_sms_messages(limit=limit)}


@router.post("/sms/send", response_model=GenericActionResponse)
async def send_manual_sms(
    body: SmsSendRequest,
    user: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.modem.send_sms(body.phone, body.message)
    container.db.add_log(
        "INFO" if res["ok"] else "WARN",
        "SMS",
        f"Manual SMS to {body.phone} by {user['username']}: {res['message']}",
    )
    return GenericActionResponse(ok=res["ok"], message=res["message"], data={"raw": res.get("raw", "")})


@router.post("/sms/simulate-inbound", response_model=GenericActionResponse)
async def simulate_inbound_sms(
    body: SmsSimulateInboundRequest,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    if container.config.mode != "mock":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Simulated inbound SMS is only available in mock simulator mode",
        )
    container.modem.inject_mock_inbound_sms(body.phone, body.message)
    results = await container.notifications.poll_sms_commands_once()
    return GenericActionResponse(
        ok=True,
        message=f"Processed {len(results)} simulated inbound SMS",
        data={"results": results},
    )
