"""Cytron IRIV series system telemetry, board auto-detection, and power control service."""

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
BoardFamily = Literal["picontrol", "edgeai", "unknown"]
SomModel = Literal["CM4", "CM5", "Unknown"]

_BOARD_OVERRIDE_MAP: dict[str, tuple[BoardFamily, SomModel, str]] = {
    "picontrol_cm4": ("picontrol", "CM4", "IRIV PiControl CM4"),
    "iriv_picontrol_cm4": ("picontrol", "CM4", "IRIV PiControl CM4"),
    "picontrol_cm5": ("picontrol", "CM5", "IRIV PiControl CM5"),
    "iriv_picontrol_cm5": ("picontrol", "CM5", "IRIV PiControl CM5"),
    "edgeai_cm5": ("edgeai", "CM5", "IRIV EdgeAI CM5"),
    "iriv_edgeai_cm5": ("edgeai", "CM5", "IRIV EdgeAI CM5"),
}


class SystemService:
    """Collects Cytron IRIV (PiControl CM4/CM5 & EdgeAI CM5) health metrics and handles power actions."""

    def __init__(
        self,
        mode: str = "mock",
        *,
        sys_root: Path | None = None,
        proc_root: Path | None = None,
        dev_root: Path | None = None,
    ) -> None:
        self.mode = mode
        self._sys_root = sys_root or Path("/sys")
        self._proc_root = proc_root or Path("/proc")
        self._dev_root = dev_root or Path("/dev")
        self._started_at = time.monotonic()
        self._prev_cpu_total: int | None = None
        self._prev_cpu_idle: int | None = None
        self._last_cpu_percent: float = 0.0
        self._serial_cache: str | None = None
        self._ai_hat_cache: dict[str, Any] | None = None
        self._board_profile_cache: dict[str, Any] | None = None
        self._last_power_action: dict[str, Any] | None = None
        self._pending_power_task: asyncio.Task[None] | None = None
        # Mock state for v1.2 Hostname / Timezone / NTP / PCF85063 RTC
        self._mock_hostname: str | None = None
        self._mock_timezone: str = "Asia/Bangkok"
        self._mock_ntp_enabled: bool = True
        self._mock_rtc_drift_seconds: float = 1.4
        self._mock_rtc_battery_ok: bool = True

    @staticmethod
    def _build_capabilities(board_family: BoardFamily, has_wifi: bool) -> dict[str, bool]:
        is_picontrol = board_family == "picontrol"
        is_edgeai = board_family == "edgeai"
        return {
            "has_wifi": bool(has_wifi),
            "has_ai_hat_slot": is_edgeai,
            "has_rtc_pcf85063": is_picontrol,
            "has_adc_ads1115": is_picontrol,
            "has_rs232": is_picontrol,
            "has_pwm_lighting": is_edgeai,
            "has_minipcie_reset_gpio5": is_edgeai,
        }

    @staticmethod
    def _parse_board_override() -> tuple[BoardFamily, SomModel, str] | None:
        raw = (os.getenv("IRIVM_BOARD_MODEL") or os.getenv("PICM_BOARD_MODEL") or "").strip()
        if not raw:
            return None
        key = raw.lower().replace("-", "_").replace(" ", "_")
        return _BOARD_OVERRIDE_MAP.get(key)

    def _read_dt_text(self, rel_path: str) -> str:
        p = self._proc_root / rel_path
        if not p.is_file():
            return ""
        try:
            return p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").strip()
        except Exception:
            return ""

    def _detect_has_wifi(self) -> bool:
        if (self._sys_root / "class" / "net" / "wlan0").exists():
            return True
        ieee_dir = self._sys_root / "class" / "ieee80211"
        if ieee_dir.is_dir():
            try:
                if any(ieee_dir.glob("phy*")):
                    return True
            except Exception:
                pass
        return False

    def _has_pcf85063_rtc(self) -> bool:
        rtc_dir = self._sys_root / "class" / "rtc"
        if rtc_dir.is_dir():
            for name_file in rtc_dir.glob("rtc*/name"):
                try:
                    if "pcf85063" in name_file.read_text(encoding="utf-8", errors="ignore").strip().lower():
                        return True
                except Exception:
                    continue
        i2c_dir = self._sys_root / "bus" / "i2c" / "devices"
        if i2c_dir.is_dir():
            for name_file in i2c_dir.glob("*-0051/name"):
                try:
                    if "pcf85063" in name_file.read_text(encoding="utf-8", errors="ignore").strip().lower():
                        return True
                except Exception:
                    continue
        return False

    def _has_ads1115_adc(self) -> bool:
        return (self._sys_root / "bus" / "i2c" / "devices" / "1-0048").exists()

    def _has_dual_uart_tty_acm(self) -> bool:
        acm0 = self._sys_root / "class" / "tty" / "ttyACM0" / "device"
        acm1 = self._sys_root / "class" / "tty" / "ttyACM1" / "device"
        if not (acm0.exists() and acm1.exists()):
            return False
        try:
            tty_root = (self._sys_root / "class" / "tty").resolve()
            r0 = acm0.resolve()
            r1 = acm1.resolve()
            p0 = r0.parent
            p1 = r1.parent
            if p0 == p1 and p0 != tty_root and r0 != r1:
                return True
            if (
                p0.parent == p1.parent
                and ":" in p0.name
                and ":" in p1.name
                and p0.name.split(":", 1)[0] == p1.name.split(":", 1)[0]
            ):
                return True
        except Exception:
            return False
        return False

    def _read_pci_vendors(self) -> set[str]:
        vendors: set[str] = set()
        pci_dir = self._sys_root / "bus" / "pci" / "devices"
        if not pci_dir.is_dir():
            return vendors
        for vf in pci_dir.glob("*/vendor"):
            try:
                val = vf.read_text(encoding="utf-8", errors="ignore").strip().lower()
                if val:
                    vendors.add(val)
            except Exception:
                continue
        return vendors

    def _has_edgeai_eth1_usb3(self) -> bool:
        eth1_dev = self._sys_root / "class" / "net" / "eth1" / "device"
        if not eth1_dev.exists():
            return False
        # Check r8152 driver cue via driver symlink or uevent
        driver_link = eth1_dev / "driver"
        if driver_link.exists():
            try:
                if driver_link.resolve().name.lower() == "r8152":
                    return True
            except Exception:
                pass
        uevent = eth1_dev / "uevent"
        if uevent.is_file():
            try:
                text = uevent.read_text(encoding="utf-8", errors="ignore").lower()
                if "driver=r8152" in text:
                    return True
            except Exception:
                pass
        # Check USB3 SuperSpeed (5000 Mbps) on parent USB device
        try:
            cur = eth1_dev.resolve()
            sys_resolved = self._sys_root.resolve()
            for _ in range(5):
                speed_file = cur / "speed"
                if speed_file.is_file():
                    try:
                        if speed_file.read_text(encoding="utf-8", errors="ignore").strip() == "5000":
                            return True
                    except Exception:
                        pass
                if cur == sys_resolved or cur == cur.parent:
                    break
                cur = cur.parent
        except Exception:
            pass
        return False

    def _has_hailo_hardware(self) -> bool:
        if "0x1e60" in self._read_pci_vendors():
            return True
        if self._dev_root.is_dir():
            try:
                if any(self._dev_root.glob("hailo*")):
                    return True
            except Exception:
                pass
        return False

    def _detect_board_profile(self) -> dict[str, Any]:
        if self._board_profile_cache is not None:
            return self._board_profile_cache

        dt_model = self._read_dt_text("device-tree/model")
        dt_compat = self._read_dt_text("device-tree/compatible")
        override = self._parse_board_override()

        board_family: BoardFamily = "unknown"
        som_model: SomModel = "Unknown"
        board_sku = "Cytron IRIV"

        if override is not None:
            board_family, som_model, board_sku = override
            has_wifi = True if self.mode == "mock" else self._detect_has_wifi()
            if self.mode == "mock" and not dt_model:
                dt_model = f"Raspberry Pi {som_model}"
        elif self.mode == "mock":
            board_family = "edgeai"
            som_model = "CM5"
            board_sku = "IRIV EdgeAI CM5"
            has_wifi = True
            dt_model = "Raspberry Pi CM5"
        else:
            has_wifi = self._detect_has_wifi()
            dt_model_l = dt_model.lower()
            dt_compat_l = dt_compat.lower()

            if "compute module 4" in dt_model_l or "bcm2711" in dt_compat_l:
                som_model = "CM4"
                board_family = "picontrol"
                board_sku = "IRIV PiControl CM4"
            elif "compute module 5" in dt_model_l or "bcm2712" in dt_compat_l:
                som_model = "CM5"
                has_picontrol_cue = (
                    self._has_pcf85063_rtc()
                    or self._has_ads1115_adc()
                    or self._has_dual_uart_tty_acm()
                )
                if has_picontrol_cue:
                    board_family = "picontrol"
                    board_sku = "IRIV PiControl CM5"
                else:
                    pci_vendors = self._read_pci_vendors()
                    has_edgeai_cue = (
                        "0x1e60" in pci_vendors
                        or "0x1b21" in pci_vendors
                        or self._has_edgeai_eth1_usb3()
                    )
                    if has_edgeai_cue:
                        board_family = "edgeai"
                        board_sku = "IRIV EdgeAI CM5"
                    else:
                        board_family = "unknown"
                        board_sku = "Cytron IRIV"
            else:
                som_model = "Unknown"
                board_family = "unknown"
                board_sku = "Cytron IRIV"

        base_label = board_sku if board_sku.startswith("Cytron ") else f"Cytron {board_sku}"
        board_model = f"{base_label} ({dt_model})" if dt_model else base_label

        profile: dict[str, Any] = {
            "board_family": board_family,
            "som_model": som_model,
            "board_sku": board_sku,
            "board_model": board_model,
            "capabilities": self._build_capabilities(board_family, has_wifi),
        }
        self._board_profile_cache = profile
        return profile

    def get_board_profile(self) -> dict[str, Any]:
        """Return cached board SKU, family, SoM model, and capabilities."""
        return self._detect_board_profile()

    def get_system_info(self) -> dict[str, Any]:
        if self.mode == "mock":
            return self._get_mock_system_info()
        return self._get_linux_system_info()

    def _get_mock_system_info(self) -> dict[str, Any]:
        profile = self._detect_board_profile()
        elapsed = int(time.monotonic() - self._started_at)
        wave = (elapsed % 12) - 6
        cpu_pct = round(18.4 + wave * 0.7, 1)
        temp_c = round(46.2 + wave * 0.15, 1)
        is_edgeai = profile["board_family"] == "edgeai"
        ai_hat = (
            {
                "detected": True,
                "architecture": "HAILO8",
                "model": "Hailo-8 (26 TOPS)",
                "firmware": "4.20.0",
                "board_name": "Hailo-8",
            }
            if is_edgeai
            else {
                "detected": False,
                "architecture": "",
                "model": "",
                "firmware": "",
                "board_name": "",
            }
        )
        return {
            "hostname": self._mock_hostname or ("iriv-edgeai-01" if is_edgeai else "iriv-picontrol-01"),
            "board_family": profile["board_family"],
            "som_model": profile["som_model"],
            "board_sku": profile["board_sku"],
            "board_model": profile["board_model"],
            "capabilities": dict(profile["capabilities"]),
            "serial_number": "a99740e25be10a2b",
            "ai_hat": ai_hat,
            "os_name": "Raspberry Pi OS (Debian 12 Bookworm) [Simulated]",
            "kernel": "6.6.51+rpt-rpi-2712" if profile["som_model"] == "CM5" else "6.6.51+rpt-rpi-v8",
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
        dt_serial = self._proc_root / "device-tree" / "serial-number"
        if dt_serial.is_file():
            try:
                val = dt_serial.read_bytes().replace(b"\x00", b"").decode("utf-8", errors="ignore").strip()
                if val:
                    self._serial_cache = val
                    return val
            except Exception:
                pass
        cpuinfo = self._proc_root / "cpuinfo"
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

    def _detect_ai_hat(self, board_family: BoardFamily | None = None) -> dict[str, Any]:
        empty: dict[str, Any] = {
            "detected": False,
            "architecture": "",
            "model": "",
            "firmware": "",
            "board_name": "",
        }
        family = board_family or self._detect_board_profile()["board_family"]
        if family == "picontrol":
            return empty

        if self._ai_hat_cache is not None:
            return self._ai_hat_cache

        hailortcli = shutil.which("hailortcli")
        if hailortcli:
            try:
                proc = subprocess.run(
                    [hailortcli, "fw-control", "identify"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if proc.returncode == 0:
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
                    if arch or board:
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
                pass

        # Fallback to PCIe vendor 0x1e60 or /dev/hailo* when hailortcli is missing or busy.
        # Do not permanently cache so a subsequent call can enrich firmware/model once hailortcli is idle.
        if self._has_hailo_hardware():
            return {
                "detected": True,
                "architecture": "HAILO",
                "model": "Hailo AI HAT+",
                "firmware": "",
                "board_name": "Hailo PCIe",
            }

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
        return str(self._detect_board_profile()["board_model"])

    def _read_cpu_percent(self) -> float:
        stat_file = self._proc_root / "stat"
        if not stat_file.is_file():
            return self._last_cpu_percent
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
                self._last_cpu_percent = round(min(100.0, (load1 / cores) * 100.0), 1)
                return self._last_cpu_percent
            dt = total - self._prev_cpu_total
            di = idle - self._prev_cpu_idle
            self._prev_cpu_total = total
            self._prev_cpu_idle = idle
            if dt <= 0:
                return self._last_cpu_percent
            self._last_cpu_percent = round(max(0.0, min(100.0, (1.0 - (di / dt)) * 100.0)), 1)
            return self._last_cpu_percent
        except Exception:
            return self._last_cpu_percent

    def _read_memory_mb(self) -> tuple[int, int, float]:
        meminfo = self._proc_root / "meminfo"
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
        thermal_root = self._sys_root / "class" / "thermal"
        if thermal_root.is_dir():
            for zone in sorted(thermal_root.glob("thermal_zone*")):
                type_file = zone / "type"
                temp_file = zone / "temp"
                if not (type_file.is_file() and temp_file.is_file()):
                    continue
                try:
                    ztype = type_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
                    if ztype == "cpu-thermal":
                        raw = int(temp_file.read_text(encoding="utf-8").strip())
                        return round(raw / 1000.0, 1)
                except Exception:
                    continue
        thermal = thermal_root / "thermal_zone0" / "temp"
        if thermal.is_file():
            try:
                raw = int(thermal.read_text(encoding="utf-8").strip())
                return round(raw / 1000.0, 1)
            except Exception:
                return None
        return None

    def _read_uptime_seconds(self) -> int:
        up = self._proc_root / "uptime"
        if up.is_file():
            try:
                return int(float(up.read_text(encoding="utf-8").split()[0]))
            except Exception:
                return 0
        return int(time.monotonic() - self._started_at)

    def _get_linux_system_info(self) -> dict[str, Any]:
        profile = self._detect_board_profile()
        total_mb, used_mb, mem_pct = self._read_memory_mb()
        disk = shutil.disk_usage("/")
        disk_total_gb = round(disk.total / (1024**3), 1)
        disk_used_gb = round(disk.used / (1024**3), 1)
        disk_pct = round((disk.used / disk.total) * 100.0, 1) if disk.total > 0 else 0.0
        load_avg = [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else [0.0, 0.0, 0.0]

        return {
            "hostname": socket.gethostname(),
            "board_family": profile["board_family"],
            "som_model": profile["som_model"],
            "board_sku": profile["board_sku"],
            "board_model": profile["board_model"],
            "capabilities": dict(profile["capabilities"]),
            "serial_number": self._read_serial_number(),
            "ai_hat": self._detect_ai_hat(profile["board_family"]),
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

    # ── System Identity, Timezone / NTP & Hardware RTC (v1.2) ─────────────
    COMMON_TIMEZONES: list[str] = [
        "Asia/Bangkok",
        "Asia/Kuala_Lumpur",
        "Asia/Singapore",
        "Asia/Jakarta",
        "Asia/Ho_Chi_Minh",
        "Asia/Manila",
        "Asia/Tokyo",
        "Asia/Seoul",
        "Asia/Shanghai",
        "Asia/Taipei",
        "Asia/Kolkata",
        "Asia/Dubai",
        "UTC",
        "Europe/London",
        "Europe/Berlin",
        "America/New_York",
        "America/Chicago",
        "America/Los_Angeles",
        "Australia/Sydney",
    ]

    def list_timezones(self) -> list[str]:
        zones = list(self.COMMON_TIMEZONES)
        if self.mode != "mock":
            timedatectl = shutil.which("timedatectl")
            if timedatectl:
                try:
                    proc = subprocess.run(
                        [timedatectl, "list-timezones"],
                        capture_output=True,
                        text=True,
                        timeout=4,
                    )
                    if proc.returncode == 0:
                        for line in proc.stdout.splitlines():
                            tz = line.strip()
                            if tz and tz not in zones:
                                zones.append(tz)
                except Exception:
                    pass
        return zones

    def _read_rtc_status_linux(self) -> dict[str, Any]:
        profile = self._detect_board_profile()
        has_pcf = self._has_pcf85063_rtc() or bool(profile["capabilities"].get("has_rtc_pcf85063"))
        rtc_dev = self._dev_root / "rtc0"
        present = rtc_dev.exists() or has_pcf
        chip_name = ""
        name_file = self._sys_root / "class" / "rtc" / "rtc0" / "name"
        if name_file.is_file():
            try:
                chip_name = name_file.read_text(encoding="utf-8", errors="ignore").strip()
            except Exception:
                chip_name = ""
        if not chip_name and has_pcf:
            chip_name = "pcf85063"

        rtc_time_iso: str | None = None
        drift_seconds: float | None = None
        battery_ok: bool | None = True if present else None

        if present:
            since_epoch = self._sys_root / "class" / "rtc" / "rtc0" / "since_epoch"
            if since_epoch.is_file():
                try:
                    rtc_ep = int(since_epoch.read_text(encoding="utf-8").strip())
                    now_ep = time.time()
                    rtc_time_iso = datetime.fromtimestamp(rtc_ep, tz=timezone.utc).isoformat()
                    drift_seconds = round(rtc_ep - now_ep, 2)
                    # Uninitialized/dead battery RTC often resets to year 2000 or 1970
                    if rtc_ep < 1_577_836_800:  # < 2020-01-01
                        battery_ok = False
                except Exception:
                    pass
            if rtc_time_iso is None:
                hwclock = shutil.which("hwclock")
                if hwclock:
                    try:
                        proc = subprocess.run(
                            [hwclock, "--show", "--utc"],
                            capture_output=True,
                            text=True,
                            timeout=3,
                        )
                        if proc.returncode == 0 and proc.stdout.strip():
                            rtc_time_iso = proc.stdout.strip()
                        else:
                            battery_ok = False
                    except Exception:
                        pass

        return {
            "present": present,
            "device": "/dev/rtc0" if present else "",
            "chip_name": chip_name or ("PCF85063" if has_pcf else ""),
            "rtc_time": rtc_time_iso,
            "drift_seconds": drift_seconds,
            "battery_ok": battery_ok,
        }

    def get_time_and_identity(self) -> dict[str, Any]:
        profile = self._detect_board_profile()
        now_utc = datetime.now(timezone.utc)
        if self.mode == "mock":
            is_edgeai = profile["board_family"] == "edgeai"
            hostname = self._mock_hostname or ("iriv-edgeai-01" if is_edgeai else "iriv-picontrol-01")
            rtc_present = bool(profile["capabilities"].get("has_rtc_pcf85063", False)) or True
            rtc_ts = datetime.fromtimestamp(now_utc.timestamp() + self._mock_rtc_drift_seconds, tz=timezone.utc)
            return {
                "hostname": hostname,
                "timezone": self._mock_timezone,
                "ntp_enabled": self._mock_ntp_enabled,
                "ntp_synchronized": self._mock_ntp_enabled,
                "system_time_utc": now_utc.isoformat(),
                "rtc": {
                    "present": rtc_present,
                    "device": "/dev/rtc0 (SIMULATOR)" if rtc_present else "",
                    "chip_name": "rtc-pcf85063",
                    "rtc_time": rtc_ts.isoformat() if rtc_present else None,
                    "drift_seconds": self._mock_rtc_drift_seconds if rtc_present else None,
                    "battery_ok": self._mock_rtc_battery_ok if rtc_present else None,
                },
            }

        tz_name = "UTC"
        ntp_enabled = False
        ntp_synced = False
        timedatectl = shutil.which("timedatectl")
        if timedatectl:
            try:
                proc = subprocess.run(
                    [timedatectl, "show", "-p", "Timezone", "-p", "NTP", "-p", "NTPSynchronized"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if proc.returncode == 0:
                    for line in proc.stdout.splitlines():
                        if "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip()
                        if k == "Timezone" and v:
                            tz_name = v
                        elif k == "NTP":
                            ntp_enabled = v.lower() == "yes"
                        elif k == "NTPSynchronized":
                            ntp_synced = v.lower() == "yes"
            except Exception:
                pass
        else:
            tz_file = Path("/etc/timezone")
            if tz_file.is_file():
                try:
                    tz_name = tz_file.read_text(encoding="utf-8").strip() or "UTC"
                except Exception:
                    pass

        return {
            "hostname": socket.gethostname(),
            "timezone": tz_name,
            "ntp_enabled": ntp_enabled,
            "ntp_synchronized": ntp_synced,
            "system_time_utc": now_utc.isoformat(),
            "rtc": self._read_rtc_status_linux(),
        }

    def set_hostname(self, new_hostname: str) -> dict[str, Any]:
        target = new_hostname.strip()
        if self.mode == "mock":
            self._mock_hostname = target
            return {
                "ok": True,
                "message": f"[MOCK] Hostname updated to '{target}'",
                "data": self.get_time_and_identity(),
            }

        old_hostname = socket.gethostname()
        hostnamectl = shutil.which("hostnamectl")
        try:
            if hostnamectl:
                proc = subprocess.run(
                    [hostnamectl, "set-hostname", target],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if proc.returncode != 0:
                    return {
                        "ok": False,
                        "message": f"hostnamectl failed: {(proc.stderr or proc.stdout).strip()}",
                        "data": self.get_time_and_identity(),
                    }
            else:
                Path("/etc/hostname").write_text(target + "\n", encoding="utf-8")
                subprocess.run(["hostname", target], capture_output=True, timeout=3)

            # Safely update 127.0.1.1 entry in /etc/hosts so sudo/local resolution never stalls
            hosts_path = Path("/etc/hosts")
            if hosts_path.is_file():
                lines = hosts_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                replaced = False
                new_lines: list[str] = []
                for line in lines:
                    stripped = line.strip()
                    if stripped.startswith("127.0.1.1"):
                        new_lines.append(f"127.0.1.1\t{target}")
                        replaced = True
                    elif old_hostname and stripped.endswith(f"\t{old_hostname}") and stripped.startswith("127."):
                        new_lines.append(line.replace(old_hostname, target))
                        replaced = True
                    else:
                        new_lines.append(line)
                if not replaced:
                    new_lines.append(f"127.0.1.1\t{target}")
                hosts_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        except Exception as exc:
            return {
                "ok": False,
                "message": f"Failed to update hostname: {exc}",
                "data": self.get_time_and_identity(),
            }

        return {
            "ok": True,
            "message": f"Hostname updated to '{target}'",
            "data": self.get_time_and_identity(),
        }

    def set_time_config(
        self,
        *,
        timezone_name: str,
        ntp_enabled: bool,
        manual_time_iso: str | None = None,
    ) -> dict[str, Any]:
        if self.mode == "mock":
            self._mock_timezone = timezone_name
            self._mock_ntp_enabled = bool(ntp_enabled)
            return {
                "ok": True,
                "message": f"[MOCK] Timezone set to {timezone_name} (NTP={'ON' if ntp_enabled else 'OFF'})",
                "data": self.get_time_and_identity(),
            }

        timedatectl = shutil.which("timedatectl")
        if not timedatectl:
            return {
                "ok": False,
                "message": "timedatectl is not available on this host",
                "data": self.get_time_and_identity(),
            }

        try:
            p1 = subprocess.run([timedatectl, "set-timezone", timezone_name], capture_output=True, text=True, timeout=5)
            if p1.returncode != 0:
                return {
                    "ok": False,
                    "message": f"Invalid timezone '{timezone_name}': {(p1.stderr or p1.stdout).strip()}",
                    "data": self.get_time_and_identity(),
                }
            p2 = subprocess.run(
                [timedatectl, "set-ntp", "true" if ntp_enabled else "false"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if p2.returncode != 0:
                return {
                    "ok": False,
                    "message": f"Failed to configure NTP: {(p2.stderr or p2.stdout).strip()}",
                    "data": self.get_time_and_identity(),
                }
            if not ntp_enabled and manual_time_iso:
                # Parse ISO string and format cleanly for timedatectl set-time "YYYY-MM-DD HH:MM:SS"
                dt = datetime.fromisoformat(manual_time_iso.replace("Z", "+00:00"))
                formatted = dt.strftime("%Y-%m-%d %H:%M:%S")
                p3 = subprocess.run([timedatectl, "set-time", formatted], capture_output=True, text=True, timeout=5)
                if p3.returncode != 0:
                    return {
                        "ok": False,
                        "message": f"Failed to set manual time: {(p3.stderr or p3.stdout).strip()}",
                        "data": self.get_time_and_identity(),
                    }
        except Exception as exc:
            return {
                "ok": False,
                "message": f"Time configuration failed: {exc}",
                "data": self.get_time_and_identity(),
            }

        return {
            "ok": True,
            "message": f"Timezone set to {timezone_name} (NTP={'ON' if ntp_enabled else 'OFF'})",
            "data": self.get_time_and_identity(),
        }

    def sync_rtc(self, direction: str = "system_to_rtc") -> dict[str, Any]:
        if self.mode == "mock":
            self._mock_rtc_drift_seconds = 0.0
            self._mock_rtc_battery_ok = True
            label = "System → RTC" if direction == "system_to_rtc" else "RTC → System"
            return {
                "ok": True,
                "message": f"[MOCK] Hardware RTC synchronized ({label})",
                "data": self.get_time_and_identity(),
            }

        hwclock = shutil.which("hwclock")
        if not hwclock:
            return {
                "ok": False,
                "message": "hwclock utility not installed",
                "data": self.get_time_and_identity(),
            }

        flag = "--systohc" if direction == "system_to_rtc" else "--hctosys"
        try:
            proc = subprocess.run([hwclock, flag, "--utc"], capture_output=True, text=True, timeout=5)
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "message": f"hwclock {flag} failed: {(proc.stderr or proc.stdout).strip()}",
                    "data": self.get_time_and_identity(),
                }
        except Exception as exc:
            return {
                "ok": False,
                "message": f"RTC sync error: {exc}",
                "data": self.get_time_and_identity(),
            }

        label = "System → Hardware RTC" if direction == "system_to_rtc" else "Hardware RTC → System"
        return {
            "ok": True,
            "message": f"Synchronized {label} successfully",
            "data": self.get_time_and_identity(),
        }
