"""Systemd unit inspector/controller and journalctl log reader/streamer."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any

from app.database import DEFAULT_SERVICES_CONFIG, Database

_UNIT_NAME_RE = re.compile(r"^[a-zA-Z0-9@_.-]+$")

CURATED_SYSTEMD_UNITS: tuple[tuple[str, str], ...] = (
    ("iriv-manager.service", "IRIV Manager Web Platform"),
    ("nodered.service", "Node-RED Industrial Flow Runtime"),
    ("cloudflared.service", "Cloudflare Tunnel Daemon"),
    ("mosquitto.service", "Mosquitto MQTT Broker"),
    ("tailscaled.service", "Tailscale Mesh VPN Daemon"),
    ("docker.service", "Docker Container Engine"),
    ("NetworkManager.service", "Linux NetworkManager"),
    ("dnsmasq.service", "DHCP / DNS Router Service"),
)

PROTECTED_NO_STOP_UNITS: set[str] = {"iriv-manager.service"}

PRIORITY_MAP: dict[str, str] = {
    "0": "EMERG",
    "1": "ALERT",
    "2": "CRIT",
    "3": "ERROR",
    "4": "WARN",
    "5": "NOTICE",
    "6": "INFO",
    "7": "DEBUG",
}


def normalize_unit_name(unit: str) -> str:
    u = unit.strip()
    if not u or not _UNIT_NAME_RE.match(u):
        raise ValueError("Invalid systemd unit name")
    if "." not in u:
        u = f"{u}.service"
    return u


class SystemdServiceManager:
    """Monitors and safely controls systemd services and reads journalctl logs."""

    def __init__(self, db: Database, mode: str = "mock") -> None:
        self.db = db
        self.mode = mode
        self._mock_units: dict[str, dict[str, Any]] = {
            "iriv-manager.service": {
                "unit": "iriv-manager.service",
                "description": "IRIV Manager Web Platform",
                "installed": True,
                "active_state": "active",
                "sub_state": "running",
                "enabled": True,
                "pid": 1420,
                "memory_mb": 68.4,
                "protected": True,
                "pinned": False,
            },
            "nodered.service": {
                "unit": "nodered.service",
                "description": "Node-RED Industrial Flow Runtime",
                "installed": True,
                "active_state": "inactive",
                "sub_state": "dead",
                "enabled": False,
                "pid": None,
                "memory_mb": None,
                "protected": False,
                "pinned": False,
            },
            "mosquitto.service": {
                "unit": "mosquitto.service",
                "description": "Mosquitto MQTT Broker",
                "installed": True,
                "active_state": "active",
                "sub_state": "running",
                "enabled": True,
                "pid": 982,
                "memory_mb": 14.2,
                "protected": False,
                "pinned": False,
            },
            "iriv-edge-vision.service": {
                "unit": "iriv-edge-vision.service",
                "description": "Custom EdgeAI Vision Service",
                "installed": True,
                "active_state": "active",
                "sub_state": "running",
                "enabled": True,
                "pid": 2150,
                "memory_mb": 212.5,
                "protected": False,
                "pinned": True,
            },
        }

    def get_pinned_units(self) -> list[str]:
        saved = self.db.get_setting("services_config", DEFAULT_SERVICES_CONFIG) or {}
        raw = saved.get("pinned_units") or []
        return [str(u) for u in raw if isinstance(u, str) and u.strip()]

    def pin_unit(self, unit: str) -> list[str]:
        norm = normalize_unit_name(unit)
        pinned = self.get_pinned_units()
        if norm not in pinned:
            pinned.append(norm)
            self.db.set_setting("services_config", {"pinned_units": pinned})
        if self.mode == "mock" and norm not in self._mock_units:
            self._mock_units[norm] = {
                "unit": norm,
                "description": f"User Pinned Service ({norm})",
                "installed": True,
                "active_state": "active",
                "sub_state": "running",
                "enabled": True,
                "pid": 3100 + len(self._mock_units),
                "memory_mb": 24.0,
                "protected": norm in PROTECTED_NO_STOP_UNITS,
                "pinned": True,
            }
        return pinned

    def unpin_unit(self, unit: str) -> list[str]:
        norm = normalize_unit_name(unit)
        pinned = [u for u in self.get_pinned_units() if u != norm]
        self.db.set_setting("services_config", {"pinned_units": pinned})
        if self.mode == "mock" and norm in self._mock_units:
            curated_names = {u for u, _ in CURATED_SYSTEMD_UNITS}
            if norm not in curated_names:
                self._mock_units.pop(norm, None)
        return pinned

    def _inspect_linux_unit(self, unit: str, description: str, pinned: bool) -> dict[str, Any] | None:
        systemctl = shutil.which("systemctl")
        if not systemctl:
            return None
        try:
            proc = subprocess.run(
                [
                    systemctl,
                    "show",
                    unit,
                    "--no-pager",
                    "--property=LoadState,ActiveState,SubState,UnitFileState,MainPID,MemoryCurrent,Description",
                ],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode != 0:
                return None
            props: dict[str, str] = {}
            for line in proc.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    props[k.strip()] = v.strip()
            load_state = props.get("LoadState", "not-found")
            installed = load_state != "not-found"
            if not installed and not pinned:
                return None
            pid_raw = props.get("MainPID", "0")
            pid = int(pid_raw) if pid_raw.isdigit() and int(pid_raw) > 0 else None
            mem_raw = props.get("MemoryCurrent", "")
            mem_mb: float | None = None
            if mem_raw.isdigit():
                val = int(mem_raw)
                if 0 < val < (1 << 60):
                    mem_mb = round(val / (1024 * 1024), 1)
            return {
                "unit": unit,
                "description": description or props.get("Description") or unit,
                "installed": installed,
                "active_state": props.get("ActiveState", "unknown"),
                "sub_state": props.get("SubState", "unknown"),
                "enabled": props.get("UnitFileState", "").lower() == "enabled",
                "pid": pid,
                "memory_mb": mem_mb,
                "protected": unit in PROTECTED_NO_STOP_UNITS,
                "pinned": pinned,
            }
        except Exception:
            return None

    def list_units(self) -> list[dict[str, Any]]:
        pinned = self.get_pinned_units()
        if self.mode == "mock":
            out = []
            for item in self._mock_units.values():
                d = dict(item)
                d["pinned"] = d["unit"] in pinned or bool(d.get("pinned"))
                out.append(d)
            return out

        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for unit, desc in CURATED_SYSTEMD_UNITS:
            seen.add(unit)
            info = self._inspect_linux_unit(unit, desc, pinned=unit in pinned)
            if info is not None:
                results.append(info)
        for unit in pinned:
            if unit in seen:
                continue
            seen.add(unit)
            info = self._inspect_linux_unit(unit, "", pinned=True)
            if info is not None:
                results.append(info)
        return results

    def control_unit(self, unit: str, action: str) -> dict[str, Any]:
        norm = normalize_unit_name(unit)
        act = action.lower().strip()
        if act not in ("start", "stop", "restart", "enable", "disable"):
            raise ValueError(f"Unsupported systemd action: {action}")
        if norm in PROTECTED_NO_STOP_UNITS and act in ("stop", "disable"):
            raise ValueError(f"Stopping or disabling '{norm}' from Web UI is blocked for safety")

        if self.mode == "mock":
            entry = self._mock_units.get(norm)
            if entry is None:
                raise ValueError(f"Unit '{norm}' not found")
            if act in ("start", "restart"):
                entry["active_state"] = "active"
                entry["sub_state"] = "running"
                entry["pid"] = (entry["pid"] or 2000) + 1
                entry["memory_mb"] = entry["memory_mb"] or 32.0
            elif act == "stop":
                entry["active_state"] = "inactive"
                entry["sub_state"] = "dead"
                entry["pid"] = None
                entry["memory_mb"] = None
            elif act == "enable":
                entry["enabled"] = True
            elif act == "disable":
                entry["enabled"] = False
            return {"ok": True, "message": f"[MOCK] systemctl {act} {norm} succeeded", "unit": dict(entry)}

        systemctl = shutil.which("systemctl")
        if not systemctl:
            return {"ok": False, "message": "systemctl is not available on this host"}
        try:
            proc = subprocess.run([systemctl, act, norm], capture_output=True, text=True, timeout=15)
            if proc.returncode != 0:
                return {"ok": False, "message": f"systemctl {act} {norm} failed: {(proc.stderr or proc.stdout).strip()}"}
        except Exception as exc:
            return {"ok": False, "message": f"systemctl {act} {norm} error: {exc}"}

        refreshed = self._inspect_linux_unit(norm, "", pinned=norm in self.get_pinned_units())
        return {"ok": True, "message": f"Executed systemctl {act} {norm}", "unit": refreshed}

    def get_logs(
        self,
        *,
        unit: str | None = None,
        priority: str | None = None,
        lines: int = 150,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        limit = max(10, min(int(lines), 1000))
        norm_unit = normalize_unit_name(unit) if unit and unit.lower() != "all" else None
        prio_filter = (priority or "").strip().lower()
        search_l = (search or "").strip().lower()

        if self.mode == "mock":
            now = datetime.now(timezone.utc)
            sample_entries = [
                ("iriv-manager.service", "INFO", "IRIV Manager v1.2.0 telemetry ring-buffer sample recorded"),
                ("iriv-manager.service", "INFO", "4G LTE Watchdog ping 8.8.8.8 OK via usb0 (rtt=24.3ms)"),
                ("mosquitto.service", "INFO", "New client connected from 192.168.10.105 as plc-gateway-01"),
                ("iriv-edge-vision.service", "INFO", "Hailo-8 inference pipeline running at 29.8 FPS (temp=47.2C)"),
                ("iriv-manager.service", "WARN", "Cellular RSRP dipped to -102 dBm briefly on B3 FDD"),
                ("iriv-edge-vision.service", "NOTICE", "PWM Lighting channel L0 brightness adjusted to 65%"),
                ("iriv-manager.service", "INFO", "OLED carousel rendered page 'system' on i2c-1 0x3c"),
                ("nodered.service", "INFO", "Node-RED service inactive (managed via Settings)"),
            ]
            out: list[dict[str, Any]] = []
            for idx, (u_name, level, msg) in enumerate(sample_entries):
                if norm_unit and u_name != norm_unit:
                    continue
                if prio_filter and prio_filter != "all" and level.lower() != prio_filter:
                    continue
                if search_l and search_l not in msg.lower() and search_l not in u_name.lower():
                    continue
                ts = (now - timedelta(seconds=(len(sample_entries) - idx) * 18)).isoformat()
                out.append(
                    {
                        "timestamp": ts,
                        "unit": u_name,
                        "priority": level,
                        "pid": 1420 + idx,
                        "message": msg,
                    }
                )
            return out[-limit:]

        journalctl = shutil.which("journalctl")
        if not journalctl:
            return []

        cmd = [journalctl, "--no-pager", "-o", "json", "-n", str(limit)]
        if norm_unit:
            cmd.extend(["-u", norm_unit])
        if prio_filter and prio_filter != "all":
            valid_p = {
                "error": "3",
                "err": "3",
                "warn": "4",
                "warning": "4",
                "notice": "5",
                "info": "6",
                "debug": "7",
                "crit": "2",
            }
            p_arg = valid_p.get(prio_filter, prio_filter if prio_filter in PRIORITY_MAP else None)
            if p_arg:
                cmd.extend(["-p", p_arg])

        entries: list[dict[str, Any]] = []
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            for raw_line in proc.stdout.splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    obj = json.loads(raw_line)
                except Exception:
                    continue
                msg = str(obj.get("MESSAGE") or "")
                u_name = str(obj.get("_SYSTEMD_UNIT") or obj.get("SYSLOG_IDENTIFIER") or "kernel")
                if search_l and search_l not in msg.lower() and search_l not in u_name.lower():
                    continue
                ts_us = obj.get("__REALTIME_TIMESTAMP")
                if ts_us and str(ts_us).isdigit():
                    ts_iso = datetime.fromtimestamp(int(ts_us) / 1_000_000.0, tz=timezone.utc).isoformat()
                else:
                    ts_iso = datetime.now(timezone.utc).isoformat()
                p_code = str(obj.get("PRIORITY") or "6")
                entries.append(
                    {
                        "timestamp": ts_iso,
                        "unit": u_name,
                        "priority": PRIORITY_MAP.get(p_code, "INFO"),
                        "pid": int(obj["_PID"]) if str(obj.get("_PID", "")).isdigit() else None,
                        "message": msg,
                    }
                )
        except Exception:
            return []
        return entries

    async def stream_logs(self, unit: str | None = None):
        """Async generator yielding live journalctl log lines (or mock heartbeat lines in simulator mode)."""
        norm_unit = normalize_unit_name(unit) if unit and unit.lower() != "all" else None
        if self.mode == "mock":
            counter = 0
            while True:
                counter += 1
                yield {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "unit": norm_unit or "iriv-manager.service",
                    "priority": "INFO",
                    "pid": 1420,
                    "message": f"[MOCK LIVE] Heartbeat tick #{counter} — system healthy",
                }
                await asyncio.sleep(3.0)

        journalctl = shutil.which("journalctl")
        if not journalctl:
            return
        cmd = [journalctl, "-f", "-n", "20", "-o", "json"]
        if norm_unit:
            cmd.extend(["-u", norm_unit])
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                p_code = str(obj.get("PRIORITY") or "6")
                yield {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "unit": str(obj.get("_SYSTEMD_UNIT") or obj.get("SYSLOG_IDENTIFIER") or "system"),
                    "priority": PRIORITY_MAP.get(p_code, "INFO"),
                    "pid": int(obj["_PID"]) if str(obj.get("_PID", "")).isdigit() else None,
                    "message": str(obj.get("MESSAGE") or ""),
                }
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()
