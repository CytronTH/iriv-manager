"""Auto-Reconnect Watchdog Service with 3-level escalating cellular recovery."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.database import Database
from app.modules.cellular.modem_service import ModemService
from app.modules.cellular.network_manager import NetworkManagerAdapter


class WatchdogService:
    """Monitors cellular internet connectivity via ping and triggers escalating recovery."""

    def __init__(
        self,
        db: Database,
        modem: ModemService,
        network: NetworkManagerAdapter,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.modem = modem
        self.network = network
        self._on_event = on_event
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._check_lock = asyncio.Lock()

        # Live runtime state
        self.consecutive_failures: int = 0
        self.recovery_stage: int = 0  # 0=healthy, 1=bounced, 2=soft_reset, 3=hard_reset
        self.last_check_at: str | None = None
        self.last_check_ok: bool | None = None
        self.last_target: str | None = None
        self.last_rtt_ms: float | None = None
        self.last_action: str = "IDLE"
        self.last_hard_reset_monotonic: float = 0.0
        self.total_checks: int = 0
        self.total_recoveries: int = 0

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="cellular-watchdog")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def get_status(self) -> dict[str, Any]:
        cfg = self.db.get_setting("watchdog", {})
        cooldown = int(cfg.get("hard_reset_cooldown_seconds", 300))
        cooldown_remaining = 0
        if self.last_hard_reset_monotonic > 0:
            elapsed = time.monotonic() - self.last_hard_reset_monotonic
            if elapsed < cooldown:
                cooldown_remaining = int(cooldown - elapsed)

        return {
            "running": self._task is not None and not self._task.done(),
            "enabled": bool(cfg.get("enabled", True)),
            "consecutive_failures": self.consecutive_failures,
            "fail_threshold": int(cfg.get("fail_threshold", 3)),
            "recovery_stage": self.recovery_stage,
            "last_check_at": self.last_check_at,
            "last_check_ok": self.last_check_ok,
            "last_target": self.last_target,
            "last_rtt_ms": self.last_rtt_ms,
            "last_action": self.last_action,
            "total_checks": self.total_checks,
            "total_recoveries": self.total_recoveries,
            "hard_reset_cooldown_remaining": cooldown_remaining,
            "config": cfg,
        }

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.db.get_setting("watchdog", {})
            interval = max(10, int(cfg.get("interval_seconds", 30)))
            if cfg.get("enabled", True):
                try:
                    await self.run_check_once()
                except Exception as exc:
                    self.db.add_log("ERROR", "WATCHDOG", f"Watchdog check error: {exc}")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    async def run_check_once(self) -> dict[str, Any]:
        """Run one connectivity healthcheck and execute recovery escalation if threshold reached."""
        async with self._check_lock:
            cfg = self.db.get_setting("watchdog", {})
            net_cfg, detected = self.modem.sync_network_interface()
            targets = cfg.get("ping_targets") or ["8.8.8.8"]
            timeout = int(cfg.get("ping_timeout_seconds", 4))
            iface = net_cfg.get("cellular_interface", "usb0")
            threshold = int(cfg.get("fail_threshold", 3))

            # If no cellular modem is attached/detected on hardware mode, skip aggressive ping/reset spam
            if self.modem.mode == "hardware":
                probe = await self.modem.transport.send_at("AT", timeout=1.0)
                if not probe.ok:
                    self.total_checks += 1
                    self.last_check_at = datetime.now(timezone.utc).isoformat()
                    self.last_check_ok = False
                    self.last_action = "MODEM_OFFLINE"
                    return self.get_status()

                # If the detected cellular interface is DOWN or has no IPv4 yet (e.g. QMI/MBIM/ECM after boot
                # or USB mode switch), proactively establish the data session before counting failures.
                if detected is not None:
                    ifaces = await self.network.get_interfaces(net_cfg)
                    cur_iface = next((i for i in ifaces if i["name"] == iface), None)
                    if cur_iface is None or not cur_iface.get("ipv4"):
                        conn_res = await self.modem.ensure_data_connection(force_reconnect=False)
                        if conn_res.get("interface"):
                            iface = conn_res["interface"]
                        self.db.add_log(
                            "INFO" if conn_res.get("ok") else "WARN",
                            "WATCHDOG",
                            f"Auto-connect ({detected['mode']} / {iface}): {conn_res.get('message', '')}",
                            {"mode": detected["mode"], "interface": iface, "ok": bool(conn_res.get("ok"))},
                        )

            ok = False
            used_target = targets[0]
            rtt: float | None = None
            for target in targets:
                used_target = target
                res = await self.network.ping_check(target=target, count=1, timeout=timeout, interface=iface)
                if res["ok"]:
                    ok = True
                    rtt = res.get("avg_ms")
                    break

            self.total_checks += 1
            self.last_check_at = datetime.now(timezone.utc).isoformat()
            self.last_check_ok = ok
            self.last_target = used_target
            self.last_rtt_ms = rtt

            if ok:
                if self.consecutive_failures > 0 or self.recovery_stage > 0:
                    prev_fails = self.consecutive_failures
                    prev_stage = self.recovery_stage
                    self.db.add_log(
                        "INFO",
                        "WATCHDOG",
                        f"Cellular connectivity restored (ping {used_target} OK via {iface}, rtt={rtt}ms)",
                        {"previous_failures": prev_fails, "previous_stage": prev_stage, "interface": iface},
                    )
                    await self._emit_event(
                        "watchdog_restored",
                        severity="info",
                        title="4G Connectivity Restored",
                        message=f"Cellular link restored via {iface} (ping {used_target} OK, rtt={rtt}ms)",
                        payload={"previous_failures": prev_fails, "previous_stage": prev_stage, "interface": iface},
                    )
                self.consecutive_failures = 0
                self.recovery_stage = 0
                self.last_action = "HEALTHY"
                return self.get_status()

            self.consecutive_failures += 1
            self.db.add_log(
                "WARN",
                "WATCHDOG",
                f"Ping healthcheck failed ({self.consecutive_failures}/{threshold}) via {iface} to {targets}",
                {"targets": targets, "interface": iface},
            )

            if self.consecutive_failures < threshold:
                self.last_action = f"FAIL_COUNT_{self.consecutive_failures}"
                return self.get_status()

            # Threshold reached — execute next escalation level
            await self._escalate_recovery(cfg, net_cfg, iface, detected)
            return self.get_status()

    async def _escalate_recovery(
        self,
        cfg: dict[str, Any],
        net_cfg: dict[str, Any],
        iface: str,
        detected: dict[str, Any] | None = None,
    ) -> None:
        self.total_recoveries += 1
        active_profile = self.db.get_active_profile()

        # Level 1: PDP Reactivate + Linux Interface Bounce (mode-aware for QMI/MBIM/ECM/RNDIS)
        if self.recovery_stage < 1 and cfg.get("enable_interface_bounce", True):
            self.recovery_stage = 1
            self.last_action = "LEVEL_1_INTERFACE_BOUNCE"
            mode_label = detected["mode"] if detected else "CELLULAR"
            self.db.add_log("WARN", "WATCHDOG", f"Recovery Level 1: Re-activating {mode_label} data & bouncing {iface}")
            if not detected or detected.get("mode") not in ("QMI", "MBIM"):
                await self.modem.driver.reactivate_pdp()
            await self.network.bounce_interface(iface, cfg=net_cfg, profile=active_profile)
            return

        # Level 2: Modem Soft Reset (AT+CFUN=1,1) + Re-apply active profile
        if self.recovery_stage < 2 and cfg.get("enable_soft_reset", True):
            self.recovery_stage = 2
            self.last_action = "LEVEL_2_SOFT_RESET"
            self.db.add_log("WARN", "WATCHDOG", "Recovery Level 2: Modem Soft Reset (AT+CFUN=1,1)")
            await self.modem.soft_reboot()
            if self.modem.mode == "mock" and active_profile:
                await self.modem.apply_profile(active_profile["id"])
            return

        # Level 3: IRIV PiControl Hardware Power Cycle via GPIO 6 (with cooldown protection)
        if cfg.get("enable_hard_reset", True):
            cooldown = int(cfg.get("hard_reset_cooldown_seconds", 300))
            now = time.monotonic()
            if self.last_hard_reset_monotonic > 0 and (now - self.last_hard_reset_monotonic) < cooldown:
                remaining = int(cooldown - (now - self.last_hard_reset_monotonic))
                self.last_action = f"HARD_RESET_COOLDOWN_{remaining}S"
                self.db.add_log(
                    "WARN",
                    "WATCHDOG",
                    f"Skipping GPIO 6 hard reset due to cooldown ({remaining}s remaining)",
                )
                return

            self.recovery_stage = 3
            self.last_hard_reset_monotonic = now
            self.last_action = "LEVEL_3_GPIO_HARD_RESET"
            self.db.add_log("ERROR", "WATCHDOG", "Recovery Level 3: IRIV GPIO 6 Hardware Power Cycle")
            await self._emit_event(
                "watchdog_hard_reset",
                severity="critical",
                title="Watchdog Level 3 GPIO Hard Reset",
                message=f"Cellular link down on {iface}; triggering IRIV GPIO 6 modem hardware power cycle.",
                payload={"interface": iface, "stage": 3},
            )
            await self.modem.hard_reset_gpio()
            self.consecutive_failures = 0
            return

        self.last_action = "RECOVERY_EXHAUSTED"
        self.db.add_log("ERROR", "WATCHDOG", "All enabled recovery levels exhausted; awaiting manual intervention")
        await self._emit_event(
            "watchdog_exhausted",
            severity="critical",
            title="Watchdog Recovery Exhausted",
            message=f"All recovery stages exhausted on {iface}; manual check required.",
            payload={"interface": iface, "stage": self.recovery_stage},
        )

    async def _emit_event(
        self,
        kind: str,
        *,
        severity: str,
        title: str,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if self._on_event is None:
            return
        try:
            await self._on_event(
                {
                    "kind": kind,
                    "event_type": "watchdog",
                    "severity": severity,
                    "title": title,
                    "message": message,
                    "payload": payload or {},
                }
            )
        except Exception:
            pass
