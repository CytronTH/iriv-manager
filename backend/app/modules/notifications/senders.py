"""Pluggable async notification channel senders (Telegram, LINE, Webhook, MQTT, SMTP, 4G SMS)."""

from __future__ import annotations

import asyncio
import copy
import json
import smtplib
from email.message import EmailMessage
from typing import Any, Awaitable, Callable

import httpx

MASKED_SECRET_VALUE = "••••••••"

CHANNEL_SECRET_KEYS: dict[str, set[str]] = {
    "telegram": {"bot_token"},
    "line": {"channel_access_token"},
    "webhook": {"auth_header", "secret_header_value"},
    "mqtt": {"password"},
    "smtp": {"password"},
    "sms": set(),
}


def mask_channel_secrets(channel: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of channel dict with sensitive token/password fields masked for safe UI display."""
    out = copy.deepcopy(channel)
    ch_type = str(out.get("channel_type") or "")
    cfg = out.get("config")
    if isinstance(cfg, dict):
        secret_keys = CHANNEL_SECRET_KEYS.get(ch_type, set())
        for k in list(cfg.keys()):
            if k in secret_keys and cfg[k]:
                cfg[k] = MASKED_SECRET_VALUE
    return out


def merge_channel_config_preserving_secrets(
    channel_type: str,
    incoming_cfg: dict[str, Any],
    existing_cfg: dict[str, Any] | None,
) -> dict[str, Any]:
    """Preserve previously stored tokens/passwords when UI submits masked placeholder values."""
    prev = existing_cfg or {}
    merged = copy.deepcopy(incoming_cfg)
    secret_keys = CHANNEL_SECRET_KEYS.get(channel_type, set())
    for k in secret_keys:
        if k in merged and merged[k] in (MASKED_SECRET_VALUE, "__REDACTED__"):
            merged[k] = prev.get(k, "")
    return merged


def _render_template_str(template: str, ctx: dict[str, Any]) -> str:
    text = template
    for key, val in ctx.items():
        text = text.replace("{{" + key + "}}", str(val))
    return text


def _build_default_text(event: dict[str, Any]) -> str:
    sev = str(event.get("severity") or "info").upper()
    host = str(event.get("hostname") or "IRIV")
    title = str(event.get("title") or "Notification")
    msg = str(event.get("message") or "")
    return f"[{sev}] {host} — {title}\n{msg}".strip()


async def send_telegram(config: dict[str, Any], event: dict[str, Any], *, mock: bool = False) -> tuple[bool, str]:
    token = str(config.get("bot_token") or "").strip()
    chat_id = str(config.get("chat_id") or "").strip()
    if not token or not chat_id:
        return False, "Telegram bot_token and chat_id are required"
    text = _build_default_text(event)
    if mock:
        return True, f"[MOCK] Telegram sent to chat {chat_id}"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "text": text})
            if 200 <= resp.status_code < 300:
                return True, "Telegram message delivered"
            return False, f"Telegram HTTP {resp.status_code}: {resp.text[:160]}"
    except Exception as exc:
        return False, f"Telegram error: {exc}"


async def send_line_messaging(config: dict[str, Any], event: dict[str, Any], *, mock: bool = False) -> tuple[bool, str]:
    token = str(config.get("channel_access_token") or "").strip()
    to_id = str(config.get("to") or "").strip()
    if not token or not to_id:
        return False, "LINE channel_access_token and target 'to' (User/Group ID) are required"
    text = _build_default_text(event)
    if mock:
        return True, f"[MOCK] LINE Messaging API pushed to {to_id[:12]}"
    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {
        "to": to_id,
        "messages": [{"type": "text", "text": text[:2000]}],
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, headers=headers, json=body)
            if 200 <= resp.status_code < 300:
                return True, "LINE message delivered"
            return False, f"LINE HTTP {resp.status_code}: {resp.text[:160]}"
    except Exception as exc:
        return False, f"LINE error: {exc}"


async def send_webhook(config: dict[str, Any], event: dict[str, Any], *, mock: bool = False) -> tuple[bool, str]:
    url = str(config.get("url") or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return False, "Valid http:// or https:// webhook URL is required"
    method = str(config.get("method") or "POST").upper()
    if method not in ("POST", "PUT"):
        method = "POST"

    ctx = {
        "title": event.get("title", ""),
        "message": event.get("message", ""),
        "severity": event.get("severity", "info"),
        "event_type": event.get("event_type", "alarm"),
        "hostname": event.get("hostname", ""),
        "timestamp": event.get("timestamp", ""),
        "text": _build_default_text(event),
    }

    headers: dict[str, str] = {"Content-Type": "application/json"}
    auth_header = str(config.get("auth_header") or "").strip()
    if auth_header:
        headers["Authorization"] = auth_header
    custom_hdr_name = str(config.get("secret_header_name") or "").strip()
    custom_hdr_val = str(config.get("secret_header_value") or "").strip()
    if custom_hdr_name and custom_hdr_val:
        headers[custom_hdr_name] = custom_hdr_val

    template = str(config.get("body_template") or "").strip()
    if template:
        rendered = _render_template_str(template, ctx)
        content_bytes = rendered.encode("utf-8")
    else:
        default_payload = {
            "source": "iriv-manager",
            "hostname": ctx["hostname"],
            "event_type": ctx["event_type"],
            "severity": ctx["severity"],
            "title": ctx["title"],
            "message": ctx["message"],
            "content": ctx["text"],  # Discord-friendly field
            "text": ctx["text"],     # Slack/Teams-friendly field
            "timestamp": ctx["timestamp"],
            "details": event.get("payload") or {},
        }
        content_bytes = json.dumps(default_payload, ensure_ascii=False).encode("utf-8")

    if mock:
        return True, f"[MOCK] Webhook {method} sent to {url}"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.request(method, url, headers=headers, content=content_bytes)
            if 200 <= resp.status_code < 300:
                return True, f"Webhook HTTP {resp.status_code} OK"
            return False, f"Webhook HTTP {resp.status_code}: {resp.text[:160]}"
    except Exception as exc:
        return False, f"Webhook error: {exc}"


async def send_mqtt(config: dict[str, Any], event: dict[str, Any], *, mock: bool = False) -> tuple[bool, str]:
    broker = str(config.get("broker") or "").strip()
    port = int(config.get("port") or 1883)
    topic = str(config.get("topic") or "iriv/alerts").strip()
    if not broker or not topic:
        return False, "MQTT broker host and topic are required"
    if mock:
        return True, f"[MOCK] MQTT published to {broker}:{port} topic '{topic}'"

    def _pub_sync() -> tuple[bool, str]:
        try:
            import paho.mqtt.publish as publish
        except ImportError:
            return False, "paho-mqtt package is not installed"

        payload_str = json.dumps(
            {
                "source": "iriv-manager",
                "hostname": event.get("hostname", ""),
                "event_type": event.get("event_type", "alarm"),
                "severity": event.get("severity", "warning"),
                "title": event.get("title", ""),
                "message": event.get("message", ""),
                "timestamp": event.get("timestamp", ""),
                "details": event.get("payload") or {},
            },
            ensure_ascii=False,
        )
        auth = None
        user = str(config.get("username") or "").strip()
        pwd = str(config.get("password") or "")
        if user:
            auth = {"username": user, "password": pwd}
        tls = {} if bool(config.get("use_tls", False)) else None
        qos = max(0, min(2, int(config.get("qos") or 1)))
        retain = bool(config.get("retain", False))
        try:
            publish.single(
                topic,
                payload=payload_str,
                qos=qos,
                retain=retain,
                hostname=broker,
                port=port,
                auth=auth,
                tls=tls,
            )
            return True, f"MQTT published to {topic}"
        except Exception as exc:
            return False, f"MQTT publish failed: {exc}"

    return await asyncio.to_thread(_pub_sync)


async def send_smtp(config: dict[str, Any], event: dict[str, Any], *, mock: bool = False) -> tuple[bool, str]:
    host = str(config.get("host") or "").strip()
    port = int(config.get("port") or 587)
    sender = str(config.get("from_email") or config.get("username") or "").strip()
    raw_to = config.get("to_emails") or ""
    if isinstance(raw_to, list):
        recipients = [str(x).strip() for x in raw_to if str(x).strip()]
    else:
        recipients = [x.strip() for x in str(raw_to).split(",") if x.strip()]

    if not host or not sender or not recipients:
        return False, "SMTP host, from_email, and at least one recipient are required"
    if mock:
        return True, f"[MOCK] SMTP email sent via {host}:{port} to {', '.join(recipients)}"

    def _smtp_sync() -> tuple[bool, str]:
        msg = EmailMessage()
        msg["Subject"] = f"[IRIV {str(event.get('severity', 'INFO')).upper()}] {event.get('title', 'Alert')}"
        msg["From"] = sender
        msg["To"] = ", ".join(recipients)
        msg.set_content(_build_default_text(event))

        use_ssl = bool(config.get("use_ssl", False))
        use_tls = bool(config.get("use_tls", True))
        user = str(config.get("username") or "").strip()
        pwd = str(config.get("password") or "")
        try:
            if use_ssl:
                with smtplib.SMTP_SSL(host, port, timeout=12) as srv:
                    if user:
                        srv.login(user, pwd)
                    srv.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=12) as srv:
                    if use_tls:
                        srv.starttls()
                    if user:
                        srv.login(user, pwd)
                    srv.send_message(msg)
            return True, f"Email delivered to {', '.join(recipients)}"
        except Exception as exc:
            return False, f"SMTP error: {exc}"

    return await asyncio.to_thread(_smtp_sync)


async def send_sms_channel(
    config: dict[str, Any],
    event: dict[str, Any],
    *,
    sms_sender: Callable[[str, str], Awaitable[dict[str, Any]]],
) -> tuple[bool, str]:
    raw_phones = config.get("recipients") or config.get("phones") or []
    if isinstance(raw_phones, str):
        phones = [p.strip() for p in raw_phones.split(",") if p.strip()]
    else:
        phones = [str(p).strip() for p in raw_phones if str(p).strip()]
    if not phones:
        return False, "At least one recipient phone number is required for SMS channel"

    text = _build_default_text(event)
    sent_ok: list[str] = []
    errors: list[str] = []
    for phone in phones:
        res = await sms_sender(phone, text)
        if res.get("ok"):
            sent_ok.append(phone)
        else:
            errors.append(f"{phone}: {res.get('message', 'failed')}")

    if sent_ok and not errors:
        return True, f"SMS sent to {', '.join(sent_ok)}"
    if sent_ok:
        return False, f"Partial SMS ({len(sent_ok)}/{len(phones)}): {'; '.join(errors)}"
    return False, f"SMS failed: {'; '.join(errors)}"


async def dispatch_channel(
    channel: dict[str, Any],
    event: dict[str, Any],
    *,
    mock: bool = False,
    sms_sender: Callable[[str, str], Awaitable[dict[str, Any]]] | None = None,
) -> tuple[bool, str]:
    ch_type = str(channel.get("channel_type") or "").lower()
    cfg = channel.get("config") or {}

    if cfg.get("_mock_force_fail"):
        return False, "[MOCK] Simulated delivery failure"

    if ch_type == "telegram":
        return await send_telegram(cfg, event, mock=mock)
    if ch_type == "line":
        return await send_line_messaging(cfg, event, mock=mock)
    if ch_type == "webhook":
        return await send_webhook(cfg, event, mock=mock)
    if ch_type == "mqtt":
        return await send_mqtt(cfg, event, mock=mock)
    if ch_type == "smtp":
        return await send_smtp(cfg, event, mock=mock)
    if ch_type == "sms":
        if sms_sender is None:
            return False, "Cellular SMS transport is not available"
        return await send_sms_channel(cfg, event, sms_sender=sms_sender)
    return False, f"Unsupported channel type: {ch_type}"
