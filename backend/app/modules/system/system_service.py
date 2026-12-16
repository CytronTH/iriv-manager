"""IRIV PiControl system telemetry service (CPU, RAM, Disk, SoC Temp, Board Info)."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import time
from pathlib import Path
from typing import Any


class SystemService:
    """Collects IRIV PiControl (Raspberry Pi CM4/CM5) system health metrics or mock telemetry."""

    def __init__(self, mode: str = "mock") -> None:
        self.mode = mode
        self._started_at = time.monotonic()
        self._prev_cpu_total: int | None = None
        self._prev_cpu_idle: int | None = None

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
            "board_model": "Cytron IRIV PiControl (Raspberry Pi CM4)",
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
