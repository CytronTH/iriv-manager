"""Unified Notification Engine: multi-channel dispatch, persistent retry queue, and 4G SMS Remote Commands."""

from __future__ import annotations

import asyncio
import contextlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.database import DEFAULT_SMS_REMOTE_CONFIG, Database, utc_now_iso
from app.modules.cellular.modem_service import ModemService
from app.modules.notifications.senders import (
    dispatch_channel,
    mask_channel_secrets,
    merge_channel_config_preserving_secrets,
)
from app.modules.remote.tunnel_service import CloudflareTunnelService
from app.modules.system.system_service import SystemService

SEVERITY_RANK: dict[str, int] = {"info": 0, "warning": 1, "critical": 2}
BACKOFF_SECONDS: tuple[int, ...] = (30, 60, 120, 300, 600, 900)


def normalize_phone(phone: str) -> str:
    """Normalize Thai & international phone numbers for whitelist comparison (e.g. 081-234-5678 <-> +66812345678)."""
    digits = re.sub(r"[^0-9+]", "", phone.strip())
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("0") and len(digits) in (9, 10):
        return "+66" + digits[1:]
    if digits.startswith("66") and len(digits) in (10, 11):
        return "+" + digits
    return digits


class NotificationService:
    """Orchestrates external alerts across 6 channels, offline retry queue, and whitelisted 4G SMS commands."""

    def __init__(
        self,
        db: Database,
        system: SystemService,
        modem: ModemService,
        tunnel: CloudflareTunnelService,
        mode: str = "mock",
    ) -> None:
        self.db = db
        self.system = system
        self.modem = modem
        self.tunnel = tunnel
        self.mode = mode
        self._mock = mode == "mock"

        self._queue_task: asyncio.Task[None] | None = None
        self._sms_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._wake_queue = asyncio.Event()
        self._process_lock = asyncio.Lock()

    def start(self) -> None:
        self._stop_event.clear()
        if self._queue_task is None or self._queue_task.done():
            self._queue_task = asyncio.create_task(self._queue_loop(), name="notification-queue")
        if self._sms_task is None or self._sms_task.done():
            self._sms_task = asyncio.create_task(self._sms_poll_loop(), name="sms-remote-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_queue.set()
        for task in (self._queue_task, self._sms_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._queue_task = None
        self._sms_task = None

    # ── Channel Management ────────────────────────────────────────────────
    def list_channels(self, *, mask_secrets: bool = True) -> list[dict[str, Any]]:
        channels = self.db.list_notification_channels()
        return [mask_channel_secrets(c) for c in channels] if mask_secrets else channels

    def create_channel(self, data: dict[str, Any]) -> dict[str, Any]:
        ch = self.db.create_notification_channel(data)
        self.db.add_log("INFO", "NOTIFY", f"Created notification channel '{ch['name']}' ({ch['channel_type']})")
        return mask_channel_secrets(ch)

    def update_channel(self, channel_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.db.get_notification_channel(channel_id)
        if existing is None:
            return None
        payload = dict(data)
        ch_type = str(payload.get("channel_type") or existing["channel_type"])
        if "config" in payload and isinstance(payload["config"], dict):
            payload["config"] = merge_channel_config_preserving_secrets(
                ch_type,
                payload["config"],
                existing.get("config") or {},
            )
        updated = self.db.update_notification_channel(channel_id, payload)
        if updated:
            self.db.add_log("INFO", "NOTIFY", f"Updated notification channel '{updated['name']}'")
            return mask_channel_secrets(updated)
        return None

    def delete_channel(self, channel_id: int) -> bool:
        ok = self.db.delete_notification_channel(channel_id)
        if ok:
            self.db.add_log("INFO", "NOTIFY", f"Deleted notification channel #{channel_id}")
        return ok

    async def test_channel(self, channel_id: int) -> dict[str, Any]:
        ch = self.db.get_notification_channel(channel_id)
        if ch is None:
            return {"ok": False, "message": "Channel not found"}
        sys_info = self.system.get_system_info()
        event = {
            "event_type": "test",
            "severity": "info",
            "title": "IRIV Manager Test Notification",
            "message": f"Test alert from {sys_info.get('hostname', 'IRIV')} ({sys_info.get('board_sku', 'Cytron IRIV')}).",
            "hostname": sys_info.get("hostname", "IRIV"),
            "timestamp": utc_now_iso(),
            "payload": {"test": True},
        }
        ok, msg = await dispatch_channel(
            ch,
            event,
            mock=self._mock,
            sms_sender=self.modem.send_sms,
        )
        self.db.add_log(
            "INFO" if ok else "WARN",
            "NOTIFY",
            f"Test channel '{ch['name']}' ({ch['channel_type']}): {msg}",
        )
        return {"ok": ok, "message": msg}

    # ── Unified Event Enqueue & Delivery Queue ────────────────────────────
    async def enqueue_event(
        self,
        *,
        event_type: str,
        severity: str,
        title: str,
        message: str,
        payload: dict[str, Any] | None = None,
        target_channel_ids: list[int] | None = None,
        deliver_immediately: bool = False,
    ) -> list[dict[str, Any]]:
        channels = self.db.list_notification_channels()
        sev_rank = SEVERITY_RANK.get(severity.lower(), 1)
        target_set = set(int(x) for x in target_channel_ids) if target_channel_ids else None

        queued: list[dict[str, Any]] = []
        for ch in channels:
            if not ch.get("enabled"):
                continue
            if target_set is not None:
                if int(ch["id"]) not in target_set:
                    continue
            else:
                ch_events = [str(e).lower() for e in (ch.get("events") or [])]
                if event_type.lower() not in ch_events and "all" not in ch_events:
                    continue
                min_rank = SEVERITY_RANK.get(str(ch.get("min_severity") or "warning").lower(), 1)
                if sev_rank < min_rank:
                    continue

            item = self.db.enqueue_notification(
                channel_id=int(ch["id"]),
                channel_name=str(ch["name"]),
                channel_type=str(ch["channel_type"]),
                event_type=event_type,
                severity=severity,
                title=title,
                message=message,
                payload=payload or {},
            )
            queued.append(item)

        if queued:
            self._wake_queue.set()
            if deliver_immediately:
                await self.process_due_queue()
        return queued

    async def handle_alarm_triggered(self, alarm: dict[str, Any]) -> None:
        target_ids = alarm.get("notify_channel_ids") or None
        await self.enqueue_event(
            event_type="alarm",
            severity=str(alarm.get("severity") or "warning"),
            title=str(alarm.get("title") or "ALARM"),
            message=str(alarm.get("message") or ""),
            payload={
                "alarm_id": alarm.get("id"),
                "rule_id": alarm.get("rule_id"),
                "rule_name": alarm.get("rule_name"),
                "value": alarm.get("value"),
                "source": alarm.get("source"),
            },
            target_channel_ids=target_ids if target_ids else None,
        )

    async def handle_watchdog_event(self, event: dict[str, Any]) -> None:
        if event.get("kind") == "watchdog_restored":
            # Immediately wake & flush any alerts queued while WAN was down!
            self.db.reset_failed_notifications()
            self._wake_queue.set()
        await self.enqueue_event(
            event_type="watchdog",
            severity=str(event.get("severity") or "warning"),
            title=str(event.get("title") or "Watchdog Event"),
            message=str(event.get("message") or ""),
            payload=event.get("payload") or {},
        )

    async def process_due_queue(self) -> int:
        async with self._process_lock:
            now_iso = utc_now_iso()
            due_items = self.db.get_due_notifications(now_iso, limit=25)
            processed = 0
            hostname = self.system.get_system_info().get("hostname", "IRIV")

            for item in due_items:
                processed += 1
                ch = self.db.get_notification_channel(int(item["channel_id"]))
                attempts = int(item["attempts"]) + 1
                max_attempts = int(item["max_attempts"])

                if ch is None or not ch.get("enabled"):
                    self.db.update_notification_queue_item(
                        int(item["id"]),
                        status="dead",
                        attempts=attempts,
                        last_error="Channel deleted or disabled",
                    )
                    continue

                event = {
                    "event_type": item["event_type"],
                    "severity": item["severity"],
                    "title": item["title"],
                    "message": item["message"],
                    "hostname": hostname,
                    "timestamp": item["created_at"],
                    "payload": item.get("payload") or {},
                }
                ok, msg = await dispatch_channel(
                    ch,
                    event,
                    mock=self._mock,
                    sms_sender=self.modem.send_sms,
                )
                if ok:
                    self.db.update_notification_queue_item(
                        int(item["id"]),
                        status="sent",
                        attempts=attempts,
                        last_error="",
                        sent_at=utc_now_iso(),
                    )
                else:
                    if attempts >= max_attempts:
                        self.db.update_notification_queue_item(
                            int(item["id"]),
                            status="dead",
                            attempts=attempts,
                            last_error=msg[:300],
                        )
                    else:
                        delay = BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)]
                        next_at = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()
                        self.db.update_notification_queue_item(
                            int(item["id"]),
                            status="failed",
                            attempts=attempts,
                            next_retry_at=next_at,
                            last_error=msg[:300],
                        )
            return processed

    async def retry_failed_now(self) -> dict[str, Any]:
        reset_cnt = self.db.reset_failed_notifications()
        self._wake_queue.set()
        processed = await self.process_due_queue()
        return {"reset_count": reset_cnt, "processed_count": processed}

    async def _queue_loop(self) -> None:
        while not self._stop_event.is_set():
            with contextlib.suppress(Exception):
                await self.process_due_queue()
            self._wake_queue.clear()
            try:
                await asyncio.wait_for(self._wake_queue.wait(), timeout=15.0)
            except asyncio.TimeoutError:
                continue

    # ── 4G SMS Remote Command Engine ──────────────────────────────────────
    def get_sms_remote_config(self, *, mask_pin: bool = True) -> dict[str, Any]:
        saved = self.db.get_setting("sms_remote", {})
        cfg = dict(DEFAULT_SMS_REMOTE_CONFIG)
        if isinstance(saved, dict):
            cfg.update(saved)
        if mask_pin and cfg.get("pin"):
            cfg["pin"] = "••••"
        return cfg

    def update_sms_remote_config(self, incoming: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_sms_remote_config(mask_pin=False)
        merged = dict(existing)
        merged.update(incoming)
        if merged.get("pin") in ("••••", "••••••••", "__REDACTED__"):
            merged["pin"] = existing.get("pin", "")
        # Clean whitelist entries
        wl = [str(p).strip() for p in (merged.get("whitelist") or []) if str(p).strip()]
        merged["whitelist"] = wl
        self.db.set_setting("sms_remote", merged)
        self.db.add_log(
            "INFO",
            "SMS",
            f"Updated SMS Remote Command settings (enabled={merged['enabled']}, whitelist={len(wl)} numbers)",
        )
        return self.get_sms_remote_config(mask_pin=True)

    async def _execute_sms_command(self, sender_phone: str, body: str) -> tuple[str, str]:
        """Validate whitelist/PIN and run supported remote SMS command. Returns (command_tag, reply_text)."""
        cfg = self.get_sms_remote_config(mask_pin=False)
        norm_sender = normalize_phone(sender_phone)
        allowed = {normalize_phone(p) for p in (cfg.get("whitelist") or []) if str(p).strip()}

        if not allowed or norm_sender not in allowed:
            self.db.add_log("WARN", "SMS", f"Rejected SMS command from non-whitelisted number {sender_phone}")
            return "REJECTED_UNAUTH", ""

        tokens = body.strip().split()
        if not tokens:
            return "EMPTY", ""

        required_pin = str(cfg.get("pin") or "").strip()
        if required_pin:
            # Expect "<PIN> <COMMAND>" or "PIN <PIN> <COMMAND>"
            if len(tokens) >= 3 and tokens[0].upper() == "PIN" and tokens[1] == required_pin:
                tokens = tokens[2:]
            elif len(tokens) >= 2 and tokens[0] == required_pin:
                tokens = tokens[1:]
            else:
                self.db.add_log("WARN", "SMS", f"Rejected SMS command from {sender_phone}: invalid PIN")
                return "REJECTED_PIN", "IRIV: Invalid PIN"

        cmd_text = " ".join(tokens).upper()
        sys_info = self.system.get_system_info()
        host = sys_info.get("hostname", "IRIV")

        if cmd_text == "STATUS" and cfg.get("allow_status", True):
            cell = await self.modem.get_full_status()
            rsrp = (cell.get("signal") or {}).get("rsrp")
            reply = (
                f"{host} OK | CPU:{sys_info.get('cpu_percent')}% "
                f"T:{sys_info.get('temperature_c')}C | "
                f"4G:{cell.get('connection_state')} IP:{cell.get('cellular_ip') or '-'} RSRP:{rsrp}"
            )
            return "STATUS", reply

        if cmd_text == "REBOOT" and cfg.get("allow_reboot", True):
            await self.system.request_power_action("reboot", actor=f"sms:{sender_phone}", source="sms", delay_seconds=3.0)
            return "REBOOT", f"{host}: Rebooting in 3s..."

        if cmd_text in ("4G RESET", "MODEM RESET") and cfg.get("allow_4g_reset", True):
            await self.modem.soft_reboot()
            return "4G_RESET", f"{host}: 4G modem soft reset initiated."

        if cmd_text == "TUNNEL START" and cfg.get("allow_tunnel", True):
            res = await self.tunnel.start(tunnel_mode="quick", duration_minutes=60, enable_support_passcode=True)
            url = res.get("public_url") or "(starting)"
            code = res.get("support_passcode") or "-"
            return "TUNNEL_START", f"{host} Tunnel: {url} | user:support pass:{code} (60m)"

        if cmd_text == "TUNNEL STOP" and cfg.get("allow_tunnel", True):
            await self.tunnel.stop(reason=f"SMS command from {sender_phone}")
            return "TUNNEL_STOP", f"{host}: Remote Support tunnel stopped."

        return "UNKNOWN", f"{host}: Unknown/disabled cmd. Try: STATUS, REBOOT, 4G RESET, TUNNEL START, TUNNEL STOP"

    async def poll_sms_commands_once(self) -> list[dict[str, Any]]:
        cfg = self.get_sms_remote_config(mask_pin=False)
        if not cfg.get("enabled", False):
            return []

        inbox = await self.modem.list_modem_sms()
        results: list[dict[str, Any]] = []
        for msg in inbox:
            phone = str(msg.get("phone") or "").strip()
            body = str(msg.get("body") or "").strip()
            idx = msg.get("index")
            cmd_tag, reply = await self._execute_sms_command(phone, body)
            saved = self.db.add_sms_message(
                direction="in",
                phone=phone,
                body=body,
                status="executed" if not cmd_tag.startswith("REJECTED") and cmd_tag != "UNKNOWN" else cmd_tag.lower(),
                command_executed=cmd_tag,
                modem_index=int(idx) if idx is not None else None,
            )
            if reply:
                await self.modem.send_sms(phone, reply)
            if idx is not None:
                with contextlib.suppress(Exception):
                    await self.modem.delete_modem_sms(int(idx))
            results.append({"sms": saved, "command": cmd_tag, "reply": reply})
        return results

    async def _sms_poll_loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.get_sms_remote_config(mask_pin=False)
            interval = max(10, int(cfg.get("poll_interval_seconds", 20)))
            if cfg.get("enabled", False):
                with contextlib.suppress(Exception):
                    await self.poll_sms_commands_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue
