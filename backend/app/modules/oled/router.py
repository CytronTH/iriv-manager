"""FastAPI endpoints for OLED Display control, preview, hardware setup, Node-RED takeover, and Push API."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.deps import (
    AppContainer,
    authenticate_token,
    get_container,
    get_current_user,
    require_admin_user,
)
from app.core.security import COOKIE_NAME
from app.models.schemas import (
    GenericActionResponse,
    OledConfigUpdate,
    OledControlRequest,
    OledHardwareUpdate,
    OledLogoUploadRequest,
    OledPushMessageRequest,
)

router = APIRouter(prefix="/api/oled", tags=["oled"])


def _authorize_push_request(request: Request, container: AppContainer) -> str:
    """Allow Admin JWT session, valid X-API-Key header, or localhost (when explicitly enabled)."""
    # 1. Check standard JWT session cookie or Bearer token
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_hdr = request.headers.get("Authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
    if token:
        user = authenticate_token(token, container)
        if user is not None and user.get("role") == "admin":
            return f"web:{user.get('username', 'admin')}"

    # 2. Check Push API settings
    cfg = container.oled.get_config()
    push_cfg = cfg.get("push_api", {})
    if not push_cfg.get("enabled", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="OLED Push API is disabled in settings",
        )

    expected_key = str(push_cfg.get("api_key") or "")
    provided_key = (request.headers.get("X-API-Key") or "").strip()
    if provided_key and expected_key and secrets.compare_digest(provided_key, expected_key):
        return "api_key"

    client_host = request.client.host if request.client else ""
    if push_cfg.get("allow_localhost_no_key", False) and client_host in ("127.0.0.1", "::1", "localhost"):
        return "localhost"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid Admin session or X-API-Key header required for OLED Push API",
    )


@router.get("/status")
async def get_oled_status(
    user: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    is_admin = user.get("role", "admin") == "admin"
    return await container.oled.get_status(include_api_key=is_admin)


@router.get("/preview.png")
async def get_oled_preview_png(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> Response:
    png_bytes = container.oled.get_preview_png()
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.put("/config", response_model=GenericActionResponse)
async def update_oled_config(
    body: OledConfigUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    patch = body.model_dump(exclude_none=True)
    updated = await container.oled.update_config(patch)
    return GenericActionResponse(ok=True, message="OLED display configuration saved", data={"config": updated})


@router.put("/hardware", response_model=GenericActionResponse)
async def update_oled_hardware(
    body: OledHardwareUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    hw = await container.oled.update_hardware(body.model_dump())
    return GenericActionResponse(ok=True, message="OLED hardware settings applied", data={"hardware": hw})


@router.post("/hardware/scan")
async def scan_i2c_hardware(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    buses = await container.oled.scan_i2c()
    return {"ok": True, "buses": buses}


@router.post("/control", response_model=GenericActionResponse)
async def control_oled(
    body: OledControlRequest,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.oled.control(
        action=body.action,
        page_id=body.page_id,
        press_type=body.press_type,
    )
    return GenericActionResponse(ok=bool(res.get("ok")), message=str(res.get("message", "")), data=res)


@router.post("/logo", response_model=GenericActionResponse)
async def upload_oled_logo(
    body: OledLogoUploadRequest,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    try:
        res = await container.oled.upload_logo(
            image_b64=body.image_b64,
            threshold=body.threshold,
            dither=body.dither,
            invert=body.invert,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid image: {exc}") from exc
    return GenericActionResponse(ok=True, message=res["message"], data=res)


@router.delete("/logo", response_model=GenericActionResponse)
async def delete_oled_logo(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.oled.delete_logo()
    return GenericActionResponse(ok=True, message=res["message"], data=res)


@router.get("/nodered/status")
async def get_nodered_oled_status(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.oled.get_nodered_status()


@router.post("/nodered/takeover", response_model=GenericActionResponse)
async def takeover_nodered_oled(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.oled.takeover_nodered()
    return GenericActionResponse(ok=bool(res.get("ok")), message=str(res.get("message", "")), data=res)


@router.post("/nodered/restore", response_model=GenericActionResponse)
async def restore_nodered_oled(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    res = await container.oled.restore_nodered()
    return GenericActionResponse(ok=bool(res.get("ok")), message=str(res.get("message", "")), data=res)


@router.post("/push", response_model=GenericActionResponse)
async def push_oled_message(
    body: OledPushMessageRequest,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    source = _authorize_push_request(request, container)
    res = await container.oled.push_message(
        title=body.title,
        message=body.message,
        lines=body.lines,
        ttl_seconds=body.ttl_seconds,
        priority=body.priority,
        wake_screen=body.wake_screen,
        source=source,
    )
    return GenericActionResponse(ok=bool(res.get("ok")), message=str(res.get("message", "")), data=res)


@router.delete("/push", response_model=GenericActionResponse)
async def clear_oled_push_message(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    _authorize_push_request(request, container)
    res = await container.oled.clear_push_message()
    return GenericActionResponse(ok=True, message=res["message"], data=res)


@router.post("/push-api/regenerate-key", response_model=GenericActionResponse)
async def regenerate_oled_api_key(
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    new_key = container.oled.regenerate_api_key()
    return GenericActionResponse(ok=True, message="Regenerated OLED Push API key", data={"api_key": new_key})
