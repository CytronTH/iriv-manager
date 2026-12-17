"""IRIV PiControl system telemetry and power control service."""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import socket
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

PowerAction = Literal["reboot", "shutdown"]


class SystemService:
    """Collects IRIV PiControl (Raspberry Pi CM4/CM5) system health metrics and handles power actions."""

    def __init__(self, mode: str = "mock") -> None:
        self.mode = mode
        self._started_at = time.monotonic()
        self._prev_cpu_total: int | None = None
        self._prev_cpu_idle: int | None = None
        self._serial_cache: str | None = None
        self._ai_hat_cache: dict[str, Any] | None = None
        self._last_power_action: dict[str, Any] | None = None
        self._pending_power_task: asyncio.Task[None] | None = None

    def get_system_info(self) -> dict[str, Any]:
        if self.mode == "mock":
            return self._get_mock_system_info()
        return self._get_linux_system_info()

    def _get_mock_system_info(self) -> dict[str, Any]:
        elapsed = int(time.monotonic() - self._started_at)
        wave = (elapsed % 12) - 6
        cpu_pct = round(18.4 + wave * 0.7, 1)
        temp_c = round(46.2 + wave * 0.15, 1)
        return {
            "hostname": "iriv-picontrol-01",
            "board_model": "Cytron IRIV PiControl (Raspberry Pi CM5)",
            "serial_number": "a99740e25be10a2b",
            "ai_hat": {
                "detected": True,
                "architecture": "HAILO8",
                "model": "Hailo-8 (26 TOPS)",
                "firmware": "4.20.0",
                "board_name": "Hailo-8",
            },
            "os_name": "Raspberry Pi OS (Debian 12 Bookworm) [Simulated]",
            "kernel": "6.6.51+rpt-rpi-v8",
            "architecture": "aarch64",
            "cpu_cores": 4,
            "cpu_percent": max(5.0, min(95.0, cpu_pct)),
            "load_avg": [0.42, 0.38, 0.31],
            "memory_total_mb": 4096,
            "memory_used_mb": 1148,
            "memory_percent": 28.0,
            "disk_total_gb": 32.0,
            "disk_used_gb": 6.4,
            "disk_percent": 20.0,
            "temperature_c": temp_c,
            "system_uptime_seconds": 86400 + elapsed,
            "service_uptime_seconds": elapsed,
        }

    def _read_serial_number(self) -> str:
        if self._serial_cache is not None:
            return self._serial_cache
        dt_serial = Path("/proc/device-tree/serial-number")
        if dt_serial.is_file():
            try:
                val = dt_serial.read_bytes().replace(b"\x00", b"").decode("utf-8", errors="ignore").strip()
                if val:
                    self._serial_cache = val
                    return val
            except Exception:
                pass
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            try:
                for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.lower().startswith("serial"):
                        parts = line.split(":", 1)
                        if len(parts) == 2 and parts[1].strip():
                            self._serial_cache = parts[1].strip()
                            return self._serial_cache
            except Exception:
                pass
        self._serial_cache = ""
        return ""

    def _detect_ai_hat(self) -> dict[str, Any]:
        if self._ai_hat_cache is not None:
            return self._ai_hat_cache
        empty: dict[str, Any] = {
            "detected": False,
            "architecture": "",
            "model": "",
            "firmware": "",
            "board_name": "",
        }
        hailortcli = shutil.which("hailortcli")
        if not hailortcli:
            self._ai_hat_cache = empty
            return empty
        try:
            proc = subprocess.run(
                [hailortcli, "fw-control", "identify"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if proc.returncode != 0:
                self._ai_hat_cache = empty
                return empty
            arch = ""
            fw = ""
            board = ""
            for line in proc.stdout.replace("\x00", "").splitlines():
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                kl = k.strip().lower()
                val = v.strip()
                if kl == "device architecture":
                    arch = val
                elif kl == "firmware version":
                    fw = val.split(" ", 1)[0].strip()
                elif kl == "board name":
                    board = val
            if not arch and not board:
                self._ai_hat_cache = empty
                return empty
            model = board or arch
            arch_u = arch.upper()
            if arch_u == "HAILO8L":
                model = "Hailo-8L (13 TOPS)"
            elif arch_u == "HAILO8":
                model = "Hailo-8 (26 TOPS)"
            elif arch_u == "HAILO10H":
                model = "Hailo-10H"
            self._ai_hat_cache = {
                "detected": True,
                "architecture": arch_u,
                "model": model,
                "firmware": fw,
                "board_name": board,
            }
            return self._ai_hat_cache
        except Exception:
            self._ai_hat_cache = empty
            return empty

    @property
    def last_power_action(self) -> dict[str, Any] | None:
        return self._last_power_action

    async def request_power_action(
        self,
        action: PowerAction,
        actor: str = "admin",
        source: str = "web_ui",
        delay_seconds: float = 1.5,
        on_before_execute: Any | None = None,
    ) -> dict[str, Any]:
        """Schedule a graceful board reboot or shutdown (simulated in mock mode)."""
        record = {
            "action": action,
            "actor": actor,
            "source": source,
            "mode": self.mode,
            "requested_at": datetime.now(timezone.utc).isoformat(),
            "delay_seconds": delay_seconds,
        }
        self._last_power_action = record

        if self.mode == "mock":
            if callable(on_before_execute):
                res = on_before_execute()
                if asyncio.iscoroutine(res):
                    await res
            label = "reboot" if action == "reboot" else "shutdown"
            return {
                "ok": True,
                "message": f"[MOCK] System {label} scheduled by {actor} ({source}).",
                "data": record,
            }

        async def _delayed_exec() -> None:
            await asyncio.sleep(max(0.2, delay_seconds))
            if callable(on_before_execute):
                try:
                    res = on_before_execute()
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    pass
            cmd = ["systemctl", "reboot"] if action == "reboot" else ["systemctl", "poweroff"]
            if not shutil.which("systemctl"):
                cmd = ["reboot"] if action == "reboot" else ["shutdown", "-h", "now"]
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                fallback = ["reboot"] if action == "reboot" else ["shutdown", "-h", "now"]
                try:
                    subprocess.Popen(fallback, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass

        self._pending_power_task = asyncio.create_task(_delayed_exec())
        label = "Rebooting" if action == "reboot" else "Shutting down"
        return {
            "ok": True,
            "message": f"{label} IRIV board in {delay_seconds:.1f}s...",
            "data": record,
        }

    def _read_os_pretty_name(self) -> str:
        os_rel = Path("/etc/os-release")
        if os_rel.is_file():
            for line in os_rel.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
        return f"{platform.system()} {platform.release()}"

    def _read_board_model(self) -> str:
        model_file = Path("/proc/device-tree/model")
        if model_file.is_file():
            text = model_file.read_bytes().replace(b"\x00", b"").decode("utf-8", errors="ignore").strip()
            if text:
                return f"Cytron IRIV PiControl ({text})"
        return "Cytron IRIV PiControl"

    def _read_cpu_percent(self) -> float:
        stat_file = Path("/proc/stat")
        if not stat_file.is_file():
            return 0.0
        try:
            first = stat_file.read_text(encoding="utf-8").splitlines()[0]
            parts = [int(x) for x in first.split()[1:9]]
            idle = parts[3] + parts[4]
            total = sum(parts)
            if self._prev_cpu_total is None or self._prev_cpu_idle is None:
                self._prev_cpu_total = total
                self._prev_cpu_idle = idle
                load1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
                cores = os.cpu_count() or 1
                return round(min(100.0, (load1 / cores) * 100.0), 1)
            dt = total - self._prev_cpu_total
            di = idle - self._prev_cpu_idle
            self._prev_cpu_total = total
            self._prev_cpu_idle = idle
            if dt <= 0:
                return 0.0
            return round(max(0.0, min(100.0, (1.0 - (di / dt)) * 100.0)), 1)
        except Exception:
            return 0.0

    def _read_memory_mb(self) -> tuple[int, int, float]:
        meminfo = Path("/proc/meminfo")
        if not meminfo.is_file():
            return 0, 0, 0.0
        vals: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                num = parts[1].strip().split()[0]
                if num.isdigit():
                    vals[parts[0]] = int(num)
        total_kb = vals.get("MemTotal", 0)
        avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        total_mb = total_kb // 1024
        used_mb = used_kb // 1024
        pct = round((used_kb / total_kb) * 100.0, 1) if total_kb > 0 else 0.0
        return total_mb, used_mb, pct

    def _read_temperature_c(self) -> float | None:
        thermal = Path("/sys/class/thermal/thermal_zone0/temp")
        if thermal.is_file():
            try:
                raw = int(thermal.read_text(encoding="utf-8").strip())
                return round(raw / 1000.0, 1)
            except Exception:
                return None
        return None

    def _read_uptime_seconds(self) -> int:
        up = Path("/proc/uptime")
        if up.is_file():
            try:
                return int(float(up.read_text(encoding="utf-8").split()[0]))
            except Exception:
                return 0
        return int(time.monotonic() - self._started_at)

    def _get_linux_system_info(self) -> dict[str, Any]:
        total_mb, used_mb, mem_pct = self._read_memory_mb()
        disk = shutil.disk_usage("/")
        disk_total_gb = round(disk.total / (1024**3), 1)
        disk_used_gb = round(disk.used / (1024**3), 1)
        disk_pct = round((disk.used / disk.total) * 100.0, 1) if disk.total > 0 else 0.0
        load_avg = [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else [0.0, 0.0, 0.0]

        return {
            "hostname": socket.gethostname(),
            "board_model": self._read_board_model(),
            "serial_number": self._read_serial_number(),
            "ai_hat": self._detect_ai_hat(),
            "os_name": self._read_os_pretty_name(),
            "kernel": platform.release(),
            "architecture": platform.machine(),
            "cpu_cores": os.cpu_count() or 1,
            "cpu_percent": self._read_cpu_percent(),
            "load_avg": load_avg,
            "memory_total_mb": total_mb,
            "memory_used_mb": used_mb,
            "memory_percent": mem_pct,
            "disk_total_gb": disk_total_gb,
            "disk_used_gb": disk_used_gb,
            "disk_percent": disk_pct,
            "temperature_c": self._read_temperature_c(),
            "system_uptime_seconds": self._read_uptime_seconds(),
            "service_uptime_seconds": int(time.monotonic() - self._started_at),
        }
