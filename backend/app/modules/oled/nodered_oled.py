"""Node-RED OLED flow conflict detector, safe auto-takeover, and restore manager."""

from __future__ import annotations

import copy
import glob
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.database import DEFAULT_OLED_CONFIG, Database

OLED_NODE_TYPE_RE = re.compile(r"(oled|ssd1306|sh1106)", re.IGNORECASE)
OLED_EXEC_CMD_RE = re.compile(r"(oled|ssd1306|sh1106|luma\.oled)", re.IGNORECASE)
GPIO_IN_NODE_TYPE_RE = re.compile(r"^rpi-gpio(d)?\s+in$|^rpi-gpio-in$|^gpiod?-in$", re.IGNORECASE)
GPIO_OUT_NODE_TYPE_RE = re.compile(r"^rpi-gpio(d)?\s+out$|^rpi-gpio-out$|^gpiod?-out$", re.IGNORECASE)

# Standard Raspberry Pi 40-pin header: BCM GPIO -> Physical Board Pin (used by node-red-node-pi-gpio)
BCM_TO_PHYSICAL_PIN: dict[int, int] = {
    2: 3, 3: 5, 4: 7, 14: 8, 15: 10, 17: 11, 18: 12, 27: 13, 22: 15,
    23: 16, 24: 18, 10: 19, 9: 21, 25: 22, 11: 23, 8: 24, 7: 26,
    5: 29, 6: 31, 12: 32, 13: 33, 19: 35, 16: 36, 26: 37, 20: 38, 21: 40,
}


def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


class NodeRedOledManager:
    """Detects, safely disables (with backup), and restores stock Node-RED OLED flows on IRIV."""

    def __init__(
        self,
        db: Database,
        mode: str = "mock",
        nodered_search_globs: list[str] | None = None,
        mock_nodered_active_provider: Callable[[], bool] | None = None,
    ) -> None:
        self.db = db
        self.mode = mode
        self._mock = mode == "mock"
        self._mock_nodered_active_provider = mock_nodered_active_provider
        self._nodered_globs = nodered_search_globs or [
            "/home/*/.node-red/flows*.json",
            "/root/.node-red/flows*.json",
        ]
        # Mock runtime state so Web UI and tests can exercise takeover/restore seamlessly
        self._mock_taken_over = False
        self._mock_released = False
        self._mock_backup = ""

    def _get_oled_cfg(self) -> dict[str, Any]:
        saved = self.db.get_setting("oled", {})
        if not isinstance(saved, dict):
            return copy.deepcopy(DEFAULT_OLED_CONFIG)
        return saved

    def _save_takeover_state(self, takeover_state: dict[str, Any]) -> None:
        cfg = self._get_oled_cfg()
        cfg["nodered_takeover"] = takeover_state
        self.db.set_setting("oled", cfg)

    def _find_flow_files(self) -> list[Path]:
        found: list[Path] = []
        for pattern in self._nodered_globs:
            for match in sorted(glob.glob(pattern)):
                p = Path(match)
                if not p.is_file():
                    continue
                name = p.name.lower()
                if "_cred.json" in name or ".iriv-backup-" in name or ".iriv-oled-backup-" in name or name.endswith(".bak"):
                    continue
                if p not in found:
                    found.append(p)
        return found

    @staticmethod
    def _extract_oled_nodes(
        nodes: list[Any],
        button_gpio_pin: int | None = 4,
        buzzer_gpio_pin: int | None = 19,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        tab_names = {
            str(n.get("id")): str(n.get("label") or n.get("name") or "")
            for n in nodes
            if isinstance(n, dict) and n.get("type") == "tab"
        }

        # Pass 1: Identify OLED config nodes (e.g., node-red-contrib-oled "oled-config")
        config_ids: set[str] = set()
        hw_hint: dict[str, Any] = {}
        for node in nodes:
            if not isinstance(node, dict):
                continue
            ntype = str(node.get("type") or "")
            if OLED_NODE_TYPE_RE.search(ntype):
                nid = str(node.get("id") or "")
                if "config" in ntype.lower() or "i2cBus" in node or "address" in node:
                    if nid:
                        config_ids.add(nid)
                    if not hw_hint:
                        bus_raw = node.get("i2cBus") or node.get("bus")
                        addr_raw = node.get("address") or node.get("addr")
                        w_raw = node.get("width")
                        h_raw = node.get("height")
                        if bus_raw is not None:
                            try:
                                hw_hint["i2c_bus"] = int(str(bus_raw).strip())
                            except ValueError:
                                pass
                        if addr_raw is not None:
                            s = str(addr_raw).strip().lower()
                            hw_hint["i2c_address"] = s if s.startswith("0x") else f"0x{s}"
                        if w_raw is not None and str(w_raw).isdigit():
                            hw_hint["width"] = int(str(w_raw))
                        if h_raw is not None and str(h_raw).isdigit():
                            hw_hint["height"] = int(str(h_raw))

        # Pass 2: Collect all OLED config nodes, nodes referencing them via "display",
        # any node with oled/ssd1306/sh1106 type, exec nodes running OLED scripts,
        # and GPIO nodes claiming the OLED User Button (GPIO 4) or Buzzer (GPIO 19).
        # IMPORTANT: Only match physical board pin numbers ("7" for GPIO4, "35" for GPIO19)
        # on board-numbered `rpi-gpio` nodes — NEVER on BCM-numbered `rpi-gpiod` nodes,
        # where pin "7" is BCM 7 (PiControl SPI0 CE1)!
        def _is_board_pin_node(node_type: str) -> bool:
            low = node_type.strip().lower()
            return low.startswith("rpi-gpio") and "gpiod" not in low

        def _matches_gpio_pin(node_type: str, node_obj: dict[str, Any], target_bcm: int | None) -> bool:
            if target_bcm is None:
                return False
            bcm_str = str(target_bcm)
            phys_pin = BCM_TO_PHYSICAL_PIN.get(int(target_bcm))
            phys_str = str(phys_pin) if phys_pin is not None else ""
            pin_val = str(node_obj.get("pin") or "").strip()
            bcm_val = str(node_obj.get("bcm") or "").strip()
            if bcm_val == bcm_str:
                return True
            if _is_board_pin_node(node_type):
                return bool(phys_str and pin_val == phys_str)
            return bool(pin_val == bcm_str)

        matched: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for node in nodes:
            if not isinstance(node, dict):
                continue
            nid = str(node.get("id") or "")
            if not nid or nid in seen_ids:
                continue
            ntype = str(node.get("type") or "")
            if ntype == "tab":
                continue

            reason = ""
            if nid in config_ids:
                reason = "oled_config"
            elif str(node.get("display") or "") in config_ids:
                reason = "oled_display_node"
            elif OLED_NODE_TYPE_RE.search(ntype):
                reason = "oled_type"
            elif ntype == "exec":
                cmd_str = " ".join(str(node.get(k) or "") for k in ("command", "cmd", "addpay")).strip()
                if OLED_EXEC_CMD_RE.search(cmd_str):
                    reason = "oled_exec"
            elif button_gpio_pin is not None and GPIO_IN_NODE_TYPE_RE.match(ntype.strip()):
                if _matches_gpio_pin(ntype, node, button_gpio_pin):
                    reason = "oled_button_gpio"
            elif buzzer_gpio_pin is not None and GPIO_OUT_NODE_TYPE_RE.match(ntype.strip()):
                if _matches_gpio_pin(ntype, node, buzzer_gpio_pin):
                    reason = "oled_buzzer_gpio"

            if reason:
                seen_ids.add(nid)
                matched.append(
                    {
                        "id": nid,
                        "type": ntype,
                        "name": str(node.get("name") or ntype),
                        "tab_name": tab_names.get(str(node.get("z") or ""), ""),
                        "reason": reason,
                        "disabled": bool(node.get("d", False)),
                    }
                )

        return matched, hw_hint

    def inspect(self) -> dict[str, Any]:
        cfg = self._get_oled_cfg()
        saved_tr = cfg.get("nodered_takeover") or copy.deepcopy(DEFAULT_OLED_CONFIG["nodered_takeover"])

        if self._mock:
            mock_svc_active = (
                bool(self._mock_nodered_active_provider())
                if callable(self._mock_nodered_active_provider)
                else True
            )
            taken_over = bool(self._mock_taken_over or saved_tr.get("taken_over"))
            released = bool(self._mock_released or saved_tr.get("released_to_nodered"))
            if released:
                taken_over = False
            nodes_disabled = taken_over
            active_conflict = mock_svc_active and (not nodes_disabled)
            return {
                "detected": True,
                "active_conflict": active_conflict,
                "taken_over": not active_conflict,
                "released_to_nodered": released,
                "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                "flows_path": "/home/pi/.node-red/flows.json",
                "backup_path": self._mock_backup or saved_tr.get("backup_path") or "",
                "nodered_service_active": mock_svc_active,
                "detected_hw_hint": {"i2c_bus": 1, "i2c_address": "0x3c", "width": 128, "height": 64},
                "matched_nodes": [
                    {
                        "id": "iriv-oled-cfg-01",
                        "type": "oled-config",
                        "name": "IRIV OLED 128x64",
                        "tab_name": "",
                        "reason": "oled_config",
                        "disabled": nodes_disabled,
                    },
                    {
                        "id": "iriv-oled-str-01",
                        "type": "String",
                        "name": "Display IP & Status",
                        "tab_name": "OLED",
                        "reason": "oled_display_node",
                        "disabled": nodes_disabled,
                    },
                    {
                        "id": "iriv-oled-clr-01",
                        "type": "Clear",
                        "name": "Clear OLED",
                        "tab_name": "OLED",
                        "reason": "oled_display_node",
                        "disabled": nodes_disabled,
                    },
                ],
            }

        flow_files = self._find_flow_files()
        rc_svc, out_svc, _ = _run_cmd(["systemctl", "is-active", "nodered.service"], timeout=5)
        svc_active = rc_svc == 0 and out_svc.strip() == "active"

        button_cfg = cfg.get("button") or DEFAULT_OLED_CONFIG["button"]
        btn_pin = int(button_cfg.get("gpio_pin", 4)) if button_cfg.get("enabled", True) else None
        buzzer_cfg = cfg.get("buzzer") or DEFAULT_OLED_CONFIG["buzzer"]
        buz_pin = int(buzzer_cfg.get("gpio_pin", 19)) if buzzer_cfg.get("enabled", True) else None

        for fpath in flow_files:
            try:
                nodes = json.loads(fpath.read_text(encoding="utf-8"))
                if not isinstance(nodes, list):
                    continue
            except Exception:
                continue

            matched, hw_hint = self._extract_oled_nodes(nodes, button_gpio_pin=btn_pin, buzzer_gpio_pin=buz_pin)
            if matched:
                active_conflict = svc_active and any(not m["disabled"] for m in matched)
                return {
                    "detected": True,
                    "active_conflict": active_conflict,
                    "taken_over": not active_conflict,
                    "released_to_nodered": bool(saved_tr.get("released_to_nodered", False)),
                    "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                    "flows_path": str(fpath),
                    "backup_path": str(saved_tr.get("backup_path") or ""),
                    "nodered_service_active": svc_active,
                    "detected_hw_hint": hw_hint,
                    "matched_nodes": matched,
                }

        return {
            "detected": False,
            "active_conflict": False,
            "taken_over": bool(saved_tr.get("taken_over", False)),
            "released_to_nodered": bool(saved_tr.get("released_to_nodered", False)),
            "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
            "flows_path": str(saved_tr.get("flows_path") or ""),
            "backup_path": str(saved_tr.get("backup_path") or ""),
            "nodered_service_active": svc_active,
            "detected_hw_hint": {},
            "matched_nodes": [],
        }

    def takeover_sync(self, is_auto: bool = False) -> dict[str, Any]:
        cfg = self._get_oled_cfg()
        saved_tr = cfg.get("nodered_takeover") or copy.deepcopy(DEFAULT_OLED_CONFIG["nodered_takeover"])

        if self._mock:
            self._mock_taken_over = True
            self._mock_released = False
            self._mock_backup = "/home/pi/.node-red/flows.json.iriv-oled-backup-mock.json"
            self._save_takeover_state(
                {
                    "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                    "released_to_nodered": False,
                    "taken_over": True,
                    "flows_path": "/home/pi/.node-red/flows.json",
                    "backup_path": self._mock_backup,
                    "disabled_node_ids": ["iriv-oled-cfg-01", "iriv-oled-str-01", "iriv-oled-clr-01"],
                    "taken_over_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            prefix = "[MOCK] Auto-took" if is_auto else "[MOCK] Took"
            msg = f"{prefix} over OLED control from Node-RED (backed up flows.json and disabled 3 OLED nodes)."
            self.db.add_log("INFO", "OLED", msg)
            return {"ok": True, "message": msg, "status": self.inspect()}

        info = self.inspect()
        if not info["detected"] or not info["flows_path"]:
            self._save_takeover_state(
                {
                    **saved_tr,
                    "released_to_nodered": False,
                    "taken_over": False,
                }
            )
            return {
                "ok": True,
                "message": "No conflicting Node-RED OLED nodes found; IRIV Manager controls OLED directly.",
                "status": self.inspect(),
            }

        fpath = Path(info["flows_path"])
        try:
            st = fpath.stat()
            nodes = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception as exc:
            return {"ok": False, "message": f"Failed to read Node-RED flows file {fpath}: {exc}", "status": info}

        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup_path = fpath.with_name(f"{fpath.name}.iriv-oled-backup-{ts}.json")
        try:
            shutil.copy2(fpath, backup_path)
            if hasattr(os, "chown"):
                os.chown(backup_path, st.st_uid, st.st_gid)
        except Exception as exc:
            return {"ok": False, "message": f"Failed to create backup before editing Node-RED flows: {exc}", "status": info}

        target_ids = {m["id"] for m in info["matched_nodes"]}
        disabled_ids: list[str] = []
        for node in nodes:
            if isinstance(node, dict) and str(node.get("id", "")) in target_ids:
                node["d"] = True
                disabled_ids.append(str(node["id"]))

        tmp_path = fpath.with_name(f".{fpath.name}.iriv-oled-tmp")
        try:
            tmp_path.write_text(json.dumps(nodes, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
            if hasattr(os, "chown"):
                os.chown(tmp_path, st.st_uid, st.st_gid)
            os.chmod(tmp_path, st.st_mode & 0o777)
            os.replace(tmp_path, fpath)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            return {"ok": False, "message": f"Failed to write updated flows.json: {exc}", "status": info}

        restarted = False
        if info.get("nodered_service_active"):
            rc_r, _, _ = _run_cmd(["systemctl", "restart", "nodered.service"], timeout=20)
            restarted = rc_r == 0

        merged_disabled_ids = sorted(
            set(str(x) for x in (saved_tr.get("disabled_node_ids") or [])) | set(disabled_ids)
        )
        self._save_takeover_state(
            {
                "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                "released_to_nodered": False,
                "taken_over": True,
                "flows_path": str(fpath),
                "backup_path": str(backup_path),
                "disabled_node_ids": merged_disabled_ids,
                "taken_over_at": datetime.now(timezone.utc).isoformat(),
            }
        )

        prefix = "Auto-disabled" if is_auto else "Disabled"
        msg = (
            f"{prefix} {len(disabled_ids)} Node-RED OLED node(s), saved backup to {backup_path.name}"
            + (" and restarted nodered.service" if restarted else "")
        )
        self.db.add_log(
            "INFO",
            "OLED",
            msg,
            {"flows_path": str(fpath), "backup_path": str(backup_path), "disabled_ids": disabled_ids},
        )
        return {"ok": True, "message": msg, "status": self.inspect()}

    def restore_sync(self) -> dict[str, Any]:
        cfg = self._get_oled_cfg()
        saved_tr = cfg.get("nodered_takeover") or copy.deepcopy(DEFAULT_OLED_CONFIG["nodered_takeover"])

        if self._mock:
            self._mock_taken_over = False
            self._mock_released = True
            self._mock_backup = ""
            self._save_takeover_state(
                {
                    "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                    "released_to_nodered": True,
                    "taken_over": False,
                    "flows_path": "/home/pi/.node-red/flows.json",
                    "backup_path": "",
                    "disabled_node_ids": [],
                    "taken_over_at": None,
                }
            )
            msg = "[MOCK] Restored Node-RED OLED nodes and released OLED control back to Node-RED."
            self.db.add_log("INFO", "OLED", msg)
            return {"ok": True, "message": msg, "status": self.inspect()}

        fpath = Path(str(saved_tr.get("flows_path") or ""))
        bpath = Path(str(saved_tr.get("backup_path") or ""))
        disabled_ids = set(str(x) for x in (saved_tr.get("disabled_node_ids") or []))

        if not str(fpath) or not fpath.is_file():
            # Try discovering flows file if path was not stored
            files = self._find_flow_files()
            if files:
                fpath = files[0]

        restored_mode = ""
        if fpath.is_file() and disabled_ids:
            # Safer restore: re-enable only the previously disabled OLED node IDs so user's other Node-RED edits stay intact
            try:
                st = fpath.stat()
                nodes = json.loads(fpath.read_text(encoding="utf-8"))
                re_enabled = 0
                for node in nodes:
                    if isinstance(node, dict) and str(node.get("id", "")) in disabled_ids:
                        node["d"] = False
                        re_enabled += 1
                tmp_path = fpath.with_name(f".{fpath.name}.iriv-oled-tmp")
                tmp_path.write_text(json.dumps(nodes, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
                if hasattr(os, "chown"):
                    os.chown(tmp_path, st.st_uid, st.st_gid)
                os.chmod(tmp_path, st.st_mode & 0o777)
                os.replace(tmp_path, fpath)
                restored_mode = f"re-enabled {re_enabled} OLED node(s) in {fpath.name}"
            except Exception as exc:
                return {"ok": False, "message": f"Failed to re-enable Node-RED OLED nodes: {exc}", "status": self.inspect()}
        elif str(bpath) and bpath.is_file() and str(fpath):
            try:
                st = fpath.stat() if fpath.exists() else bpath.stat()
                shutil.copy2(bpath, fpath)
                if hasattr(os, "chown"):
                    os.chown(fpath, st.st_uid, st.st_gid)
                restored_mode = f"restored {fpath.name} from {bpath.name}"
            except Exception as exc:
                return {"ok": False, "message": f"Failed to restore Node-RED backup: {exc}", "status": self.inspect()}
        else:
            # Even if no Node-RED OLED flow exists, still honor releasing control
            restored_mode = "released OLED control"

        rc_svc, out_svc, _ = _run_cmd(["systemctl", "is-active", "nodered.service"], timeout=5)
        restarted = False
        if rc_svc == 0 and out_svc.strip() == "active":
            rc_r, _, _ = _run_cmd(["systemctl", "restart", "nodered.service"], timeout=20)
            restarted = rc_r == 0

        self._save_takeover_state(
            {
                "auto_takeover": bool(saved_tr.get("auto_takeover", True)),
                "released_to_nodered": True,
                "taken_over": False,
                "flows_path": str(fpath) if str(fpath) else "",
                "backup_path": str(bpath) if str(bpath) else "",
                "disabled_node_ids": [],
                "taken_over_at": None,
            }
        )

        msg = f"Restored OLED control to Node-RED ({restored_mode})" + (" and restarted nodered.service" if restarted else "")
        self.db.add_log("INFO", "OLED", msg)
        return {"ok": True, "message": msg, "status": self.inspect()}
