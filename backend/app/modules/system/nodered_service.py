"""Centralized Node-RED systemd service manager for Cytron IRIV (PiControl / EdgeAI)."""

from __future__ import annotations

import asyncio
import glob
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.database import Database

STOCK_CYTRON_TAB_NAMES: frozenset[str] = frozenset({"misc", "oled", "dashboard", "gpio"})

_CUSTOM_INDUSTRIAL_NODE_RE = re.compile(
    r"(modbus|ads1115|ads1x15|mcp3008|serial\s*(in|out|request|-port)?|"
    r"^http\s+in$|^http\s+response$|^tcp\s+(in|out|request)$|^udp\s+(in|out)$|"
    r"^websocket\s+(in|out)$|opcua|\bs7\b|bacnet|knx|canbus|"
    r"influxdb|mysql|postgres|sqlite|mongodb|telegram|line-notify)",
    re.IGNORECASE,
)

_NON_FUNCTIONAL_NODE_TYPES: frozenset[str] = frozenset(
    {"tab", "comment", "junction", "group", "subflow"}
)


def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


class NodeRedServiceManager:
    """Inspects, analyzes flows, stops/disables, and starts/enables nodered.service cleanly."""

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

    def _find_all_flows_paths(self) -> list[Path]:
        found: list[Path] = []
        for pattern in self._nodered_globs:
            for match in sorted(glob.glob(pattern)):
                p = Path(match)
                if not p.is_file():
                    continue
                name = p.name.lower()
                if (
                    "_cred.json" in name
                    or ".iriv-backup-" in name
                    or ".iriv-oled-backup-" in name
                    or name.endswith(".bak")
                ):
                    continue
                if p not in found:
                    found.append(p)
        return found

    def _find_flows_path(self) -> str:
        paths = self._find_all_flows_paths()
        return str(paths[0]) if paths else ""

    @staticmethod
    def _is_disabled(node: dict[str, Any]) -> bool:
        return bool(node.get("d") is True or node.get("disabled") is True)

    @staticmethod
    def _is_custom_industrial_node(node: dict[str, Any]) -> bool:
        ntype = str(node.get("type") or "").strip()
        if not ntype:
            return False
        ntype_l = ntype.lower()
        # Stock EdgeAI telemetry subscribes to hailo/detections via MQTT
        if ntype_l in ("mqtt in", "mqtt out"):
            topic = str(node.get("topic") or "").strip().lower()
            return topic != "hailo/detections"
        return bool(_CUSTOM_INDUSTRIAL_NODE_RE.search(ntype))

    def analyze_flows_sync(self) -> dict[str, Any]:
        """Scan all discovered flows*.json files to detect custom non-stock Node-RED tabs/nodes."""
        if self._mock:
            return {
                "has_custom_flows": False,
                "custom_tabs": [],
                "custom_node_count": 0,
            }

        custom_tabs: list[str] = []
        seen_tabs: set[str] = set()
        custom_node_count = 0

        for fpath in self._find_all_flows_paths():
            try:
                nodes = json.loads(fpath.read_text(encoding="utf-8"))
                if not isinstance(nodes, list):
                    continue
            except Exception:
                continue

            disabled_tab_ids: set[str] = set()
            custom_tab_ids: set[str] = set()

            for node in nodes:
                if not isinstance(node, dict) or node.get("type") != "tab":
                    continue
                tab_id = str(node.get("id") or "")
                if self._is_disabled(node):
                    if tab_id:
                        disabled_tab_ids.add(tab_id)
                    continue
                label = str(node.get("label") or node.get("name") or "").strip()
                if label.lower() not in STOCK_CYTRON_TAB_NAMES:
                    if tab_id:
                        custom_tab_ids.add(tab_id)
                    display_label = label or f"Tab {tab_id or 'unnamed'}"
                    if display_label not in seen_tabs:
                        seen_tabs.add(display_label)
                        custom_tabs.append(display_label)

            for node in nodes:
                if not isinstance(node, dict):
                    continue
                ntype = str(node.get("type") or "").strip().lower()
                if not ntype or ntype in _NON_FUNCTIONAL_NODE_TYPES:
                    continue
                if self._is_disabled(node):
                    continue
                tab_z = str(node.get("z") or "")
                if tab_z and tab_z in disabled_tab_ids:
                    continue
                if (tab_z and tab_z in custom_tab_ids) or self._is_custom_industrial_node(node):
                    custom_node_count += 1

        return {
            "has_custom_flows": bool(custom_tabs) or custom_node_count > 0,
            "custom_tabs": custom_tabs,
            "custom_node_count": custom_node_count,
        }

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
        flow_analysis = self.analyze_flows_sync()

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
                **flow_analysis,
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
                **flow_analysis,
            }

        rc_load, out_load, _ = _run_cmd(
            ["systemctl", "show", "-p", "LoadState", "--value", self.SERVICE_NAME], timeout=5
        )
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
                **flow_analysis,
            }

        _, active_out, _ = _run_cmd(["systemctl", "is-active", self.SERVICE_NAME], timeout=5)
        active_state = active_out.splitlines()[0].strip() if active_out else "inactive"
        active = active_state == "active"

        _, enabled_out, _ = _run_cmd(["systemctl", "is-enabled", self.SERVICE_NAME], timeout=5)
        enabled_state = enabled_out.splitlines()[0].strip() if enabled_out else "disabled"
        enabled = enabled_state in ("enabled", "enabled-runtime")

        pid: int | None = None
        mem_mb: float | None = None
        if active:
            rc_pid, pid_out, _ = _run_cmd(
                ["systemctl", "show", "-p", "MainPID", "--value", self.SERVICE_NAME], timeout=5
            )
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
            **flow_analysis,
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
