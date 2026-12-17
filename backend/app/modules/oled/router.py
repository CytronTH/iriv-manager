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
    AlarmAckRequest,
    AlarmRuleCreate,
    AlarmRuleUpdate,
    AlarmTriggerRequest,
    BuzzerBeepRequest,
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
        buzzer_pattern=body.buzzer_pattern,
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


# ── Buzzer Endpoints ──────────────────────────────────────────────────────────
@router.post("/buzzer/beep", response_model=GenericActionResponse)
async def buzzer_beep(
    body: BuzzerBeepRequest,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    _authorize_push_request(request, container)
    if body.pattern:
        res = await container.oled.buzzer.play_pattern(body.pattern)
    else:
        res = await container.oled.buzzer.play_custom(
            duration_ms=body.duration_ms or 120,
            repeat=body.repeat,
            gap_ms=body.gap_ms,
        )
    return GenericActionResponse(
        ok=bool(res.get("ok")),
        message=str(res.get("message", "")),
        data={"buzzer": container.oled.buzzer.get_status()},
    )


@router.post("/buzzer/silence", response_model=GenericActionResponse)
async def buzzer_silence(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    _authorize_push_request(request, container)
    await container.oled.buzzer.silence()
    return GenericActionResponse(
        ok=True,
        message="Buzzer silenced",
        data={"buzzer": container.oled.buzzer.get_status()},
    )


# ── Alarm Rules & External Alarm Trigger Endpoints ────────────────────────────
@router.get("/alarms")
async def get_alarms_overview(
    _: dict[str, Any] = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    metrics = await container.oled.collect_alarm_metrics()
    snap = container.oled.alarms.get_snapshot()
    snap["metrics_snapshot"] = metrics
    return snap


@router.post("/alarms/trigger", response_model=GenericActionResponse)
async def trigger_external_alarm(
    body: AlarmTriggerRequest,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    source = _authorize_push_request(request, container)
    alarm = await container.oled.alarms.trigger_external_alarm(
        title=body.title,
        message=body.message,
        lines=body.lines,
        severity=body.severity,
        buzzer_pattern=body.buzzer_pattern,
        buzzer_repeat_interval=body.buzzer_repeat_interval,
        ttl_seconds=body.ttl_seconds,
        show_on_oled=body.show_on_oled,
        source=source,
    )
    return GenericActionResponse(
        ok=True,
        message=f"Triggered {alarm['severity']} alarm '{alarm['title']}'",
        data={"alarm": alarm},
    )


@router.post("/alarms/ack", response_model=GenericActionResponse)
async def acknowledge_alarms(
    request: Request,
    body: AlarmAckRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    source = _authorize_push_request(request, container)
    alarm_id = body.alarm_id if body else None
    res = await container.oled.alarms.acknowledge(alarm_id=alarm_id, by=source)
    return GenericActionResponse(ok=True, message=res["message"], data=res)


@router.post("/alarms/rules", response_model=GenericActionResponse)
async def create_alarm_rule(
    body: AlarmRuleCreate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    rule = container.db.create_alarm_rule(body.model_dump())
    container.db.add_log("INFO", "ALARM", f"Created alarm rule '{rule['name']}'", {"rule_id": rule["id"]})
    return GenericActionResponse(ok=True, message="Alarm rule created", data={"rule": rule})


@router.put("/alarms/rules/{rule_id}", response_model=GenericActionResponse)
async def update_alarm_rule(
    rule_id: int,
    body: AlarmRuleUpdate,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    updated = container.db.update_alarm_rule(rule_id, body.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alarm rule not found")
    return GenericActionResponse(ok=True, message="Alarm rule updated", data={"rule": updated})


@router.delete("/alarms/rules/{rule_id}", response_model=GenericActionResponse)
async def delete_alarm_rule(
    rule_id: int,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    deleted = container.db.delete_alarm_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alarm rule not found")
    # Clear any active alarm originating from this deleted rule
    await container.oled.alarms.acknowledge(alarm_id=f"rule:{rule_id}", by="rule_deleted")
    return GenericActionResponse(ok=True, message="Alarm rule deleted")


@router.post("/alarms/rules/{rule_id}/test", response_model=GenericActionResponse)
async def test_alarm_rule(
    rule_id: int,
    _: dict[str, Any] = Depends(require_admin_user),
    container: AppContainer = Depends(get_container),
) -> GenericActionResponse:
    alarm = await container.oled.alarms.test_rule(rule_id)
    if alarm is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alarm rule not found")
    return GenericActionResponse(
        ok=True,
        message=f"Test-triggered alarm rule '{alarm['title']}'",
        data={"alarm": alarm},
    )
