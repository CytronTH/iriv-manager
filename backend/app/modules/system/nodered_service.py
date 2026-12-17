"""Centralized Node-RED systemd service manager for IRIV PiControl / EdgeAI CM5."""

from __future__ import annotations

import asyncio
import glob
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.database import Database


def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


class NodeRedServiceManager:
    """Inspects, stops/disables, and starts/enables nodered.service cleanly."""

    SERVICE_NAME = "nodered.service"

    def __init__(
        self,
        db: Database,
        mode: str = "mock",
        nodered_search_globs: list[str] | None = None,
    ) -> None:
        self.db = db
        self.mode = mode
        self._mock = mode == "mock"
        self._nodered_globs = nodered_search_globs or [
            "/home/*/.node-red/flows*.json",
            "/root/.node-red/flows*.json",
        ]
        # Mock runtime state
        self._mock_installed = True
        self._mock_active = True
        self._mock_enabled = True
        self._mock_pid = 1517899
        self._mock_memory_mb = 117.2

    def is_mock_active(self) -> bool:
        return self._mock_active

    def _find_flows_path(self) -> str:
        for pattern in self._nodered_globs:
            for match in sorted(glob.glob(pattern)):
                p = Path(match)
                if not p.is_file():
                    continue
                name = p.name.lower()
                if "_cred.json" in name or ".iriv-backup-" in name or ".iriv-oled-backup-" in name or name.endswith(".bak"):
                    continue
                return str(p)
        return ""

    @staticmethod
    def _read_pid_rss_mb(pid: int) -> float | None:
        status_path = Path(f"/proc/{pid}/status")
        if not status_path.is_file():
            return None
        try:
            for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return round(int(parts[1]) / 1024.0, 1)
        except Exception:
            pass
        return None

    def get_status_sync(self) -> dict[str, Any]:
        if self._mock:
            return {
                "service_name": self.SERVICE_NAME,
                "installed": self._mock_installed,
                "active": self._mock_active,
                "active_state": "active" if self._mock_active else "inactive",
                "enabled": self._mock_enabled,
                "enabled_state": "enabled" if self._mock_enabled else "disabled",
                "pid": self._mock_pid if self._mock_active else None,
                "memory_mb": self._mock_memory_mb if self._mock_active else None,
                "port": 1880,
                "flows_path": "/home/pi/.node-red/flows.json",
                "can_manage": True,
            }

        if not shutil.which("systemctl"):
            return {
                "service_name": self.SERVICE_NAME,
                "installed": False,
                "active": False,
                "active_state": "unknown",
                "enabled": False,
                "enabled_state": "unknown",
                "pid": None,
                "memory_mb": None,
                "port": 1880,
                "flows_path": self._find_flows_path(),
                "can_manage": False,
            }

        rc_load, out_load, _ = _run_cmd(["systemctl", "show", "-p", "LoadState", "--value", self.SERVICE_NAME], timeout=5)
        load_state = out_load.strip() if rc_load == 0 else ""
        installed = load_state == "loaded"

        if not installed:
            return {
                "service_name": self.SERVICE_NAME,
                "installed": False,
                "active": False,
                "active_state": "not-found",
                "enabled": False,
                "enabled_state": "not-found",
                "pid": None,
                "memory_mb": None,
                "port": 1880,
                "flows_path": self._find_flows_path(),
                "can_manage": False,
            }

        _, active_out, _ = _run_cmd(["systemctl", "is-active", self.SERVICE_NAME], timeout=5)
        active_state = (active_out.splitlines()[0].strip() if active_out else "inactive")
        active = active_state == "active"

        _, enabled_out, _ = _run_cmd(["systemctl", "is-enabled", self.SERVICE_NAME], timeout=5)
        enabled_state = (enabled_out.splitlines()[0].strip() if enabled_out else "disabled")
        enabled = enabled_state in ("enabled", "enabled-runtime")

        pid: int | None = None
        mem_mb: float | None = None
        if active:
            rc_pid, pid_out, _ = _run_cmd(["systemctl", "show", "-p", "MainPID", "--value", self.SERVICE_NAME], timeout=5)
            if rc_pid == 0 and pid_out.isdigit() and int(pid_out) > 0:
                pid = int(pid_out)
                mem_mb = self._read_pid_rss_mb(pid)
            if mem_mb is None:
                rc_mem, mem_out, _ = _run_cmd(
                    ["systemctl", "show", "-p", "MemoryCurrent", "--value", self.SERVICE_NAME],
                    timeout=5,
                )
                if rc_mem == 0 and mem_out.isdigit():
                    raw_bytes = int(mem_out)
                    if 0 < raw_bytes < (1 << 50):
                        mem_mb = round(raw_bytes / (1024.0 * 1024.0), 1)

        return {
            "service_name": self.SERVICE_NAME,
            "installed": True,
            "active": active,
            "active_state": active_state,
            "enabled": enabled,
            "enabled_state": enabled_state,
            "pid": pid,
            "memory_mb": mem_mb,
            "port": 1880,
            "flows_path": self._find_flows_path(),
            "can_manage": True,
        }

    async def get_status(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.get_status_sync)

    def disable_sync(self, actor: str = "admin") -> dict[str, Any]:
        if self._mock:
            self._mock_active = False
            self._mock_enabled = False
            msg = "[MOCK] Stopped and disabled nodered.service. IRIV Manager now runs without Node-RED overlap."
            self.db.add_log("INFO", "SYSTEM", msg, {"actor": actor, "action": "nodered_disable"})
            return {"ok": True, "message": msg, "status": self.get_status_sync()}

        cur = self.get_status_sync()
        if not cur["installed"]:
            return {"ok": True, "message": "nodered.service is not installed on this system.", "status": cur}

        rc_stop, _, err_stop = _run_cmd(["systemctl", "stop", self.SERVICE_NAME], timeout=25)
        rc_dis, _, err_dis = _run_cmd(["systemctl", "disable", self.SERVICE_NAME], timeout=15)
        after = self.get_status_sync()
        ok = (rc_stop == 0 or not after["active"]) and (rc_dis == 0 or not after["enabled"])
        if ok:
            msg = "Stopped and disabled nodered.service successfully."
        else:
            detail = "; ".join(x for x in (err_stop, err_dis) if x)
            msg = f"Failed to fully stop/disable nodered.service: {detail or 'unknown error'}"

        self.db.add_log("INFO" if ok else "ERROR", "SYSTEM", msg, {"actor": actor, "action": "nodered_disable"})
        return {"ok": ok, "message": msg, "status": after}

    async def disable(self, actor: str = "admin") -> dict[str, Any]:
        return await asyncio.to_thread(self.disable_sync, actor)

    def enable_sync(self, actor: str = "admin") -> dict[str, Any]:
        if self._mock:
            self._mock_active = True
            self._mock_enabled = True
            msg = "[MOCK] Enabled and started nodered.service."
            self.db.add_log("INFO", "SYSTEM", msg, {"actor": actor, "action": "nodered_enable"})
            return {"ok": True, "message": msg, "status": self.get_status_sync()}

        cur = self.get_status_sync()
        if not cur["installed"]:
            return {"ok": False, "message": "nodered.service is not installed on this system.", "status": cur}

        rc_en, _, err_en = _run_cmd(["systemctl", "enable", self.SERVICE_NAME], timeout=15)
        rc_st, _, err_st = _run_cmd(["systemctl", "start", self.SERVICE_NAME], timeout=25)
        after = self.get_status_sync()
        ok = rc_en == 0 and rc_st == 0 and after["active"]
        if ok:
            msg = "Enabled and started nodered.service successfully."
        else:
            detail = "; ".join(x for x in (err_en, err_st) if x)
            msg = f"Failed to enable/start nodered.service: {detail or 'unknown error'}"

        self.db.add_log("INFO" if ok else "ERROR", "SYSTEM", msg, {"actor": actor, "action": "nodered_enable"})
        return {"ok": ok, "message": msg, "status": after}

    async def enable(self, actor: str = "admin") -> dict[str, Any]:
        return await asyncio.to_thread(self.enable_sync, actor)
