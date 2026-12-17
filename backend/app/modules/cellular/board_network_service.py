"""Board-level Network, Multi-WAN Priority, Static Routes, DHCP Router (dnsmasq), NAT/Policy Routing,
Wi-Fi (AP/Client/Off), and Node-RED Hotspot Takeover service for Cytron IRIV PiControl.
"""

from __future__ import annotations

import asyncio
import copy
import glob
import ipaddress
import json
import os
import re
import shutil
import signal
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.database import DEFAULT_BOARD_NETWORK_CONFIG, Database
from app.modules.cellular.network_manager import NetworkManagerAdapter

RUN_DIR = Path("/run/iriv-manager")
LEASE_DIR = Path("/var/lib/iriv-manager")
SYSCTL_FILE = Path("/etc/sysctl.d/99-iriv-manager-routing.conf")

HOTSPOT_CMD_PATTERN = re.compile(
    r"(nmcli\s+.*wifi\s+hotspot|nmcli\s+.*connection\s+up\s+['\"]?hotspot|hostapd|create_ap)",
    re.IGNORECASE,
)

# Policy routing table base for Pin-WAN router interfaces
POLICY_TABLE_BASE = 201
POLICY_RULE_MAIN_PREF = 900
POLICY_RULE_PIN_BASE = 1001


def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _deep_merge_defaults(default: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    result = copy.deepcopy(default)
    if not isinstance(saved, dict):
        return result
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge_defaults(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


class BoardNetworkService:
    """Manages multi-interface WAN priority, static routes, DHCP/NAT router ports, Wi-Fi, and Node-RED AP takeover."""

    def __init__(
        self,
        db: Database,
        network: NetworkManagerAdapter,
        mode: str = "mock",
        nodered_search_globs: list[str] | None = None,
        mock_nodered_active_provider: Callable[[], bool] | None = None,
    ) -> None:
        self.db = db
        self.network = network
        self.mode = mode
        self._mock = mode == "mock"
        self._mock_nodered_active_provider = mock_nodered_active_provider
        self._nodered_globs = nodered_search_globs or [
            "/home/*/.node-red/flows*.json",
            "/root/.node-red/flows*.json",
        ]
        self._dnsmasq_procs: dict[str, subprocess.Popen[bytes]] = {}
        # Mock runtime states
        self._mock_wifi_available = True
        self._mock_nodered_taken_over = False
        self._mock_nodered_backup = ""
        self._mock_wifi_connected_ssid = ""
        self._mock_wifi_ip = ""
        self._mock_eth1_connected = True
        self._mock_eth1_ip = "192.168.50.25"
        self._mock_eth1_gw = "192.168.50.1"
        self._mock_leases: dict[str, list[dict[str, Any]]] = {
            "eth1": [
                {
                    "interface": "eth1",
                    "mac": "00:1b:1b:04:22:11",
                    "ip": "192.168.20.101",
                    "hostname": "PLC-Siemens-S7",
                    "expires_at": None,
                    "is_static": False,
                },
                {
                    "interface": "eth1",
                    "mac": "00:0c:29:88:1a:4f",
                    "ip": "192.168.20.102",
                    "hostname": "HMI-Weintek-MT",
                    "expires_at": None,
                    "is_static": False,
                },
            ],
            "wlan0": [
                {
                    "interface": "wlan0",
                    "mac": "a4:83:e7:55:9c:02",
                    "ip": "10.42.0.15",
                    "hostname": "Engineer-Laptop",
                    "expires_at": None,
                    "is_static": False,
                }
            ],
        }
        # Register hook on NetworkManagerAdapter so mock interfaces/routes reflect board config
        self.network.board_state_provider = self.get_mock_board_overlay

    # ── Config Persistence ────────────────────────────────────────────────
    def get_config(self) -> dict[str, Any]:
        saved = self.db.get_setting("board_network", {})
        cfg = _deep_merge_defaults(DEFAULT_BOARD_NETWORK_CONFIG, saved)
        return cfg

    def save_config(self, cfg: dict[str, Any]) -> None:
        self.db.set_setting("board_network", cfg)

    def _resolve_cellular_iface(self) -> str:
        net_cfg = self.db.get_setting("network", {})
        return str(net_cfg.get("cellular_interface") or "usb0")

    def resolve_wan_interface_name(self, entry_iface: str) -> str:
        if entry_iface == "cellular":
            return self._resolve_cellular_iface()
        return entry_iface

    def has_wifi_hardware(self, iface: str = "wlan0") -> bool:
        """Return True if Wi-Fi radio hardware is present on this board."""
        if self._mock:
            return bool(self._mock_wifi_available)
        if self.network.interface_exists(iface):
            return True
        ieee_dir = Path("/sys/class/ieee80211")
        try:
            if ieee_dir.is_dir() and any(p.name.startswith("phy") for p in ieee_dir.iterdir()):
                return True
        except Exception:
            pass
        return False

    def compute_wan_metrics(self, cfg: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
        """Return effective WAN routing plan keyed by real Linux interface name."""
        bcfg = cfg or self.get_config()
        use_custom = bool(bcfg.get("use_custom_metrics", False))
        wifi_mode = bcfg.get("wifi", {}).get("mode", "ap")
        ifaces_cfg = bcfg.get("interfaces", {})
        cell_iface = self._resolve_cellular_iface()
        wifi_avail = self.has_wifi_hardware(bcfg.get("wifi", {}).get("interface", "wlan0"))

        plan: dict[str, dict[str, Any]] = {}
        rank = 0
        for item in bcfg.get("wan_priority", []):
            key = item["interface"]
            real_name = cell_iface if key == "cellular" else key
            is_router_or_ap = False
            reason = ""
            if key == "wlan0":
                if not wifi_avail:
                    is_router_or_ap = True
                    reason = "hardware_absent"
                elif wifi_mode != "client":
                    is_router_or_ap = True
                    reason = "wifi_ap" if wifi_mode == "ap" else "wifi_disabled"
            elif key in ifaces_cfg and ifaces_cfg[key].get("mode") == "router":
                is_router_or_ap = True
                reason = "router_dhcp"
            elif key in ifaces_cfg and ifaces_cfg[key].get("mode") == "static" and not ifaces_cfg[key].get("gateway"):
                is_router_or_ap = True
                reason = "static_no_gateway"

            effective_enabled = bool(item.get("enabled", True)) and not is_router_or_ap
            rank += 1
            metric = int(item.get("custom_metric", rank * 100)) if use_custom else rank * 100
            plan[real_name] = {
                "key": key,
                "interface": real_name,
                "rank": rank,
                "enabled": effective_enabled,
                "configured_enabled": bool(item.get("enabled", True)),
                "blocked_reason": reason,
                "metric": metric,
            }
        return plan

    # ── Mock Overlay for NetworkManagerAdapter ────────────────────────────
    def get_mock_board_overlay(self, cell_cfg: dict[str, Any]) -> dict[str, Any]:
        bcfg = self.get_config()
        plan = self.compute_wan_metrics(bcfg)
        return {
            "board_config": bcfg,
            "wan_plan": plan,
            "wifi_available": self.has_wifi_hardware(),
            "wifi_connected_ssid": self._mock_wifi_connected_ssid,
            "wifi_ip": self._mock_wifi_ip,
            "eth1_connected": self._mock_eth1_connected,
            "eth1_ip": self._mock_eth1_ip,
            "eth1_gw": self._mock_eth1_gw,
        }

    # ── Client Lockout Detection ──────────────────────────────────────────
    @staticmethod
    def detect_client_interface(client_ip: str | None, interfaces: list[dict[str, Any]]) -> str | None:
        if not client_ip:
            return None
        try:
            addr = ipaddress.IPv4Address(client_ip.strip())
        except Exception:
            return None
        if addr.is_loopback:
            return None
        for iface in interfaces:
            ip_str = iface.get("ipv4") or ""
            prefix = int(iface.get("prefix_length") or 24)
            if not ip_str:
                continue
            try:
                net = ipaddress.IPv4Interface(f"{ip_str}/{prefix}").network
                if addr in net:
                    return str(iface["name"])
            except Exception:
                continue
        return None

    # ── WAN Priority & Failover Routing ───────────────────────────────────
    async def apply_wan_priority(
        self,
        wan_priority: list[dict[str, Any]],
        use_custom_metrics: bool = False,
    ) -> dict[str, Any]:
        bcfg = self.get_config()
        bcfg["wan_priority"] = wan_priority
        bcfg["use_custom_metrics"] = bool(use_custom_metrics)
        self.save_config(bcfg)

        plan = self.compute_wan_metrics(bcfg)
        cell_iface = self._resolve_cellular_iface()

        # Sync legacy 'network' setting metrics/mode for Dashboard & Watchdog consistency
        net_cfg = dict(self.db.get_setting("network", {}))
        eth_iface = net_cfg.get("eth_interface", "eth0")
        eth_entry = plan.get(eth_iface)
        cell_entry = plan.get(cell_iface)

        eth_metric = eth_entry["metric"] if eth_entry else int(net_cfg.get("eth_metric", 100))
        cell_metric = cell_entry["metric"] if cell_entry else int(net_cfg.get("cellular_metric", 400))

        net_cfg["eth_metric"] = eth_metric
        net_cfg["cellular_metric"] = cell_metric
        if use_custom_metrics:
            net_cfg["routing_mode"] = "custom"
        elif cell_entry and eth_entry:
            if cell_entry["metric"] < eth_entry["metric"]:
                net_cfg["routing_mode"] = "cellular_primary"
            else:
                net_cfg["routing_mode"] = "eth_primary"
        self.db.set_setting("network", net_cfg)
        self.network.sync_config(net_cfg)

        if self._mock:
            self.db.add_log(
                "INFO",
                "NETWORK",
                "Updated WAN routing priority (mock)",
                {"order": [i["interface"] for i in wan_priority], "use_custom_metrics": use_custom_metrics},
            )
            return {
                "ok": True,
                "message": "[MOCK] Applied WAN routing priority order",
                "plan": plan,
            }

        res = await asyncio.to_thread(self._apply_wan_priority_linux_sync, bcfg, plan, net_cfg)
        self.db.add_log(
            "INFO" if res["ok"] else "ERROR",
            "NETWORK",
            res["message"],
            {"order": [i["interface"] for i in wan_priority], "use_custom_metrics": use_custom_metrics},
        )
        return res

    def _apply_wan_priority_linux_sync(
        self,
        bcfg: dict[str, Any],
        plan: dict[str, dict[str, Any]],
        net_cfg: dict[str, Any],
    ) -> dict[str, Any]:
        errors: list[str] = []
        cell_iface = self._resolve_cellular_iface()

        for iface_name, info in plan.items():
            if not self.network.interface_exists(iface_name):
                continue

            metric = int(info["metric"])
            enabled = bool(info["enabled"])

            if iface_name == cell_iface:
                # Update cellular route directly (supports QMI/MBIM raw_ip & ECM/RNDIS)
                self._apply_iface_metric_sync(iface_name, metric, enabled, is_cellular=True)
            else:
                err = self._apply_iface_metric_sync(iface_name, metric, enabled, is_cellular=False)
                if err:
                    errors.append(f"{iface_name}: {err}")

        # Re-sync NAT & Policy Routing tables in case primary WAN or pinned WANs changed
        self._rebuild_nat_and_policy_routing_sync(bcfg)

        if errors:
            return {
                "ok": False,
                "message": "WAN priority applied with warnings: " + "; ".join(errors),
                "plan": plan,
            }
        return {
            "ok": True,
            "message": "Applied WAN routing priority order and updated route metrics",
            "plan": plan,
        }

    def _apply_iface_metric_sync(
        self,
        iface: str,
        metric: int,
        wan_enabled: bool,
        is_cellular: bool = False,
    ) -> str | None:
        if self.network.backend_name == "nmcli":
            conn = self.network._find_nm_connection(iface)
            if conn:
                if wan_enabled:
                    _run_cmd(["nmcli", "connection", "modify", conn, "ipv4.never-default", "no", "ipv4.route-metric", str(metric)])
                else:
                    _run_cmd(["nmcli", "connection", "modify", conn, "ipv4.never-default", "yes"])
                # Apply live route update without tearing down the interface if already up
                routes = self.network._get_linux_routes_sync()
                existing_def = [r for r in routes if r.get("dst") == "default" and r.get("dev") == iface]
                if not wan_enabled:
                    for r in existing_def:
                        cmd = ["ip", "route", "del", "default", "dev", iface]
                        if r.get("gateway"):
                            cmd.extend(["via", r["gateway"]])
                        _run_cmd(cmd)
                    return None
                if existing_def:
                    gw = existing_def[0].get("gateway", "")
                    if int(existing_def[0].get("metric", 0)) != metric:
                        # Remove old metric default route and add new one atomically
                        del_cmd = ["ip", "route", "del", "default", "dev", iface]
                        if gw:
                            del_cmd.extend(["via", gw])
                        if existing_def[0].get("metric"):
                            del_cmd.extend(["metric", str(existing_def[0]["metric"])])
                        add_cmd = ["ip", "route", "replace", "default", "dev", iface, "metric", str(metric)]
                        if gw:
                            add_cmd.extend(["via", gw])
                        _run_cmd(add_cmd)
                        _run_cmd(del_cmd)
                    return None
                else:
                    # Bring connection up to restore default route if link is connected
                    _run_cmd(["nmcli", "connection", "up", conn], timeout=15)
                    return None

        # iproute2 fallback (also handles QMI/MBIM raw_ip interfaces not managed by NM)
        routes = self.network._get_linux_routes_sync()
        existing_def = [r for r in routes if r.get("dst") == "default" and r.get("dev") == iface]
        if not wan_enabled:
            for r in existing_def:
                cmd = ["ip", "route", "del", "default", "dev", iface]
                if r.get("gateway"):
                    cmd.extend(["via", r["gateway"]])
                _run_cmd(cmd)
            return None

        if existing_def:
            gw = existing_def[0].get("gateway", "")
            old_metric = int(existing_def[0].get("metric", 0))
            if old_metric != metric:
                add_cmd = ["ip", "route", "replace", "default", "dev", iface, "metric", str(metric)]
                if gw:
                    add_cmd.extend(["via", gw])
                rc, _, err = _run_cmd(add_cmd)
                if rc != 0:
                    return err
                del_cmd = ["ip", "route", "del", "default", "dev", iface]
                if gw:
                    del_cmd.extend(["via", gw])
                if old_metric:
                    del_cmd.extend(["metric", str(old_metric)])
                _run_cmd(del_cmd)
        elif is_cellular:
            return None
        return None

    # ── Static Routes ─────────────────────────────────────────────────────
    async def add_static_route(self, route_data: dict[str, Any]) -> dict[str, Any]:
        bcfg = self.get_config()
        route_entry = {
            "id": uuid.uuid4().hex[:10],
            "destination": route_data["destination"],
            "gateway": route_data.get("gateway", ""),
            "interface": route_data["interface"],
            "metric": int(route_data.get("metric", 100)),
            "comment": route_data.get("comment", ""),
        }
        routes_list: list[dict[str, Any]] = list(bcfg.get("static_routes", []))
        # Prevent exact duplicate destination+interface
        routes_list = [
            r
            for r in routes_list
            if not (r["destination"] == route_entry["destination"] and r["interface"] == route_entry["interface"])
        ]
        routes_list.append(route_entry)
        bcfg["static_routes"] = routes_list
        self.save_config(bcfg)

        if self._mock:
            self.db.add_log("INFO", "NETWORK", f"[MOCK] Added static route {route_entry['destination']} via {route_entry['interface']}", route_entry)
            return {"ok": True, "message": f"[MOCK] Added static route {route_entry['destination']}", "route": route_entry}

        ok, msg = await asyncio.to_thread(self._apply_single_static_route_sync, route_entry)
        self.db.add_log("INFO" if ok else "ERROR", "NETWORK", msg, route_entry)
        return {"ok": ok, "message": msg, "route": route_entry}

    async def delete_static_route(self, route_id: str) -> dict[str, Any]:
        bcfg = self.get_config()
        routes_list: list[dict[str, Any]] = list(bcfg.get("static_routes", []))
        target = next((r for r in routes_list if r.get("id") == route_id), None)
        if target is None:
            return {"ok": False, "message": f"Static route '{route_id}' not found"}

        bcfg["static_routes"] = [r for r in routes_list if r.get("id") != route_id]
        self.save_config(bcfg)

        if self._mock:
            self.db.add_log("INFO", "NETWORK", f"[MOCK] Removed static route {target['destination']}", target)
            return {"ok": True, "message": f"[MOCK] Removed static route {target['destination']}"}

        ok, msg = await asyncio.to_thread(self._delete_single_static_route_sync, target)
        self.db.add_log("INFO" if ok else "WARN", "NETWORK", msg, target)
        return {"ok": ok, "message": msg}

    @staticmethod
    def _build_ip_route_cmd(action: str, route: dict[str, Any]) -> list[str]:
        cmd = ["ip", "route", action, route["destination"]]
        if route.get("gateway"):
            cmd.extend(["via", route["gateway"]])
        cmd.extend(["dev", route["interface"]])
        if route.get("metric"):
            cmd.extend(["metric", str(route["metric"])])
        return cmd

    def _apply_single_static_route_sync(self, route: dict[str, Any]) -> tuple[bool, str]:
        cmd = self._build_ip_route_cmd("replace", route)
        rc, _, err = _run_cmd(cmd)
        if rc != 0:
            return False, f"Failed to apply static route {route['destination']}: {err}"
        return True, f"Applied static route {route['destination']} dev {route['interface']}"

    def _delete_single_static_route_sync(self, route: dict[str, Any]) -> tuple[bool, str]:
        cmd = self._build_ip_route_cmd("del", route)
        rc, _, err = _run_cmd(cmd)
        if rc != 0 and "no such process" not in err.lower():
            return False, f"Removed from config; kernel route delete note: {err}"
        return True, f"Removed static route {route['destination']}"

    # ── Ethernet Interface Config & DHCP Router ───────────────────────────
    async def apply_interface_config(self, iface: str, cfg_data: dict[str, Any]) -> dict[str, Any]:
        bcfg = self.get_config()
        interfaces_map = dict(bcfg.get("interfaces", {}))
        existing = interfaces_map.get(iface, {})
        merged = {**existing, **cfg_data}
        interfaces_map[iface] = merged
        bcfg["interfaces"] = interfaces_map

        # If interface is switched to router mode, disable it in WAN priority automatically
        if merged.get("mode") == "router":
            for item in bcfg.get("wan_priority", []):
                if item["interface"] == iface:
                    item["enabled"] = False
        self.save_config(bcfg)

        if self._mock:
            if iface == "eth1":
                if merged["mode"] == "router" and merged.get("dhcp"):
                    self._mock_eth1_ip = merged["dhcp"]["gateway_ip"]
                    self._mock_eth1_gw = ""
                    self._mock_eth1_connected = True
                elif merged["mode"] == "static":
                    self._mock_eth1_ip = merged.get("static_ip", "192.168.50.25")
                    self._mock_eth1_gw = merged.get("gateway", "")
                    self._mock_eth1_connected = True
                else:
                    self._mock_eth1_ip = "192.168.50.25"
                    self._mock_eth1_gw = "192.168.50.1"
                    self._mock_eth1_connected = True

            self.db.add_log(
                "INFO",
                "NETWORK",
                f"[MOCK] Applied {merged['mode']} configuration on {iface}",
                {"interface": iface, "mode": merged["mode"]},
            )
            return {
                "ok": True,
                "message": f"[MOCK] Applied {merged['mode'].upper()} on {iface}",
                "interface": iface,
                "config": merged,
            }

        res = await asyncio.to_thread(self._apply_interface_linux_sync, iface, merged, bcfg)
        self.db.add_log(
            "INFO" if res["ok"] else "ERROR",
            "NETWORK",
            res["message"],
            {"interface": iface, "mode": merged["mode"]},
        )
        return res

    def _apply_interface_linux_sync(
        self,
        iface: str,
        icfg: dict[str, Any],
        bcfg: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.network.interface_exists(iface):
            return {"ok": False, "message": f"Interface '{iface}' not found on host", "interface": iface}

        mode = icfg.get("mode", "dhcp_client")
        # Always stop existing dnsmasq on this interface first
        self._stop_dnsmasq_sync(iface)

        plan = self.compute_wan_metrics(bcfg)
        metric = int(plan.get(iface, {}).get("metric", 200))

        if self.network.backend_name == "nmcli":
            conn = self.network._find_nm_connection(iface)
            if not conn:
                conn = f"iriv-{iface}"
                _run_cmd(["nmcli", "connection", "add", "type", "ethernet", "ifname", iface, "con-name", conn])

            if mode == "dhcp_client":
                wan_enabled = bool(plan.get(iface, {}).get("enabled", True))
                cmd = [
                    "nmcli", "connection", "modify", conn,
                    "ipv4.method", "auto",
                    "ipv4.addresses", "",
                    "ipv4.gateway", "",
                    "ipv4.dns", "",
                    "ipv4.ignore-auto-dns", "no",
                    "ipv4.never-default", "no" if wan_enabled else "yes",
                    "ipv4.route-metric", str(metric),
                ]
            elif mode == "static":
                cidr = f"{icfg['static_ip']}/{int(icfg.get('prefix_length', 24))}"
                gw = (icfg.get("gateway") or "").strip()
                dns_list = [d for d in (icfg.get("dns_servers") or []) if d]
                wan_enabled = bool(gw) and bool(plan.get(iface, {}).get("enabled", True))
                cmd = [
                    "nmcli", "connection", "modify", conn,
                    "ipv4.method", "manual",
                    "ipv4.addresses", cidr,
                    "ipv4.gateway", gw,
                    "ipv4.dns", " ".join(dns_list),
                    "ipv4.ignore-auto-dns", "yes" if dns_list else "no",
                    "ipv4.never-default", "no" if wan_enabled else "yes",
                    "ipv4.route-metric", str(metric),
                ]
            else:  # router
                dhcp = icfg["dhcp"]
                cidr = f"{dhcp['gateway_ip']}/{int(dhcp.get('prefix_length', 24))}"
                cmd = [
                    "nmcli", "connection", "modify", conn,
                    "ipv4.method", "manual",
                    "ipv4.addresses", cidr,
                    "ipv4.gateway", "",
                    "ipv4.dns", "",
                    "ipv4.never-default", "yes",
                ]

            rc, _, err = _run_cmd(cmd)
            if rc != 0:
                return {"ok": False, "message": f"nmcli modify failed on {iface}: {err}", "interface": iface}
            rc_up, _, err_up = _run_cmd(["nmcli", "connection", "up", conn], timeout=15)
            if rc_up != 0:
                return {"ok": False, "message": f"nmcli up failed on {iface}: {err_up}", "interface": iface}
        else:
            # iproute2 fallback
            _run_cmd(["ip", "link", "set", "dev", iface, "up"])
            if mode == "router":
                dhcp = icfg["dhcp"]
                _run_cmd(["ip", "-4", "addr", "flush", "dev", iface])
                rc, _, err = _run_cmd(
                    ["ip", "addr", "replace", f"{dhcp['gateway_ip']}/{int(dhcp.get('prefix_length', 24))}", "dev", iface]
                )
                if rc != 0:
                    return {"ok": False, "message": f"ip addr replace failed on {iface}: {err}", "interface": iface}
            elif mode == "static":
                _run_cmd(["ip", "-4", "addr", "flush", "dev", iface])
                rc, _, err = _run_cmd(
                    ["ip", "addr", "replace", f"{icfg['static_ip']}/{int(icfg.get('prefix_length', 24))}", "dev", iface]
                )
                if rc != 0:
                    return {"ok": False, "message": f"ip addr replace failed on {iface}: {err}", "interface": iface}
                if icfg.get("gateway"):
                    _run_cmd(["ip", "route", "replace", "default", "via", icfg["gateway"], "dev", iface, "metric", str(metric)])

        if mode == "router":
            ok_dm, msg_dm = self._start_dnsmasq_sync(iface, icfg["dhcp"])
            if not ok_dm:
                return {"ok": False, "message": msg_dm, "interface": iface}

        self._rebuild_nat_and_policy_routing_sync(bcfg)
        return {
            "ok": True,
            "message": f"Applied {mode.upper()} configuration on {iface}",
            "interface": iface,
            "config": icfg,
        }

    # ── Per-Interface dnsmasq Management ──────────────────────────────────
    @staticmethod
    def render_dnsmasq_config(
        iface: str,
        dhcp_cfg: dict[str, Any],
        lease_file: Path,
        pid_file: Path,
    ) -> str:
        gw = dhcp_cfg["gateway_ip"]
        prefix = int(dhcp_cfg.get("prefix_length", 24))
        net = ipaddress.IPv4Interface(f"{gw}/{prefix}").network
        netmask = str(net.netmask)
        range_start = dhcp_cfg["range_start"]
        range_end = dhcp_cfg["range_end"]
        lease_time = dhcp_cfg.get("lease_time", "12h")
        internet_mode = dhcp_cfg.get("internet_mode", "isolated")
        dns_servers = [d for d in (dhcp_cfg.get("dns_servers") or []) if d]

        lines = [
            f"# Managed by IRIV Manager for {iface}",
            "port=0",
            f"interface={iface}",
            "bind-interfaces",
            f"listen-address={gw}",
            "dhcp-authoritative",
            f"dhcp-range={range_start},{range_end},{netmask},{lease_time}",
            f"dhcp-option=option:router,{gw}",
            f"dhcp-leasefile={lease_file}",
            f"pid-file={pid_file}",
        ]
        if internet_mode != "isolated" and dns_servers:
            lines.append(f"dhcp-option=option:dns-server,{','.join(dns_servers)}")
        else:
            # Explicitly omit external DNS in isolated OT LAN mode
            lines.append("dhcp-option=option:dns-server")

        for res in dhcp_cfg.get("reservations", []):
            mac = res["mac"].strip().lower()
            ip_val = res["ip"].strip()
            host = (res.get("hostname") or "").strip()
            if host:
                lines.append(f"dhcp-host={mac},{ip_val},{host}")
            else:
                lines.append(f"dhcp-host={mac},{ip_val}")

        return "\n".join(lines) + "\n"

    def _stop_dnsmasq_sync(self, iface: str) -> None:
        proc = self._dnsmasq_procs.pop(iface, None)
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        pid_file = RUN_DIR / f"dnsmasq-{iface}.pid"
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
                os.kill(pid, signal.SIGTERM)
                time.sleep(0.2)
            except Exception:
                pass
            try:
                pid_file.unlink(missing_ok=True)
            except Exception:
                pass

    def _start_dnsmasq_sync(self, iface: str, dhcp_cfg: dict[str, Any]) -> tuple[bool, str]:
        dnsmasq_bin = shutil.which("dnsmasq") or ("/usr/sbin/dnsmasq" if Path("/usr/sbin/dnsmasq").exists() else None)
        if not dnsmasq_bin:
            return False, "dnsmasq is not installed (run `sudo apt install -y dnsmasq-base` or `sudo bash deploy/install.sh`)"

        self._stop_dnsmasq_sync(iface)
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        LEASE_DIR.mkdir(parents=True, exist_ok=True)

        conf_file = RUN_DIR / f"dnsmasq-{iface}.conf"
        pid_file = RUN_DIR / f"dnsmasq-{iface}.pid"
        lease_file = LEASE_DIR / f"dnsmasq-{iface}.leases"
        if not lease_file.exists():
            lease_file.touch()

        conf_text = self.render_dnsmasq_config(iface, dhcp_cfg, lease_file, pid_file)
        conf_file.write_text(conf_text, encoding="utf-8")

        # Test configuration first
        rc_test, _, err_test = _run_cmd([dnsmasq_bin, "--test", f"--conf-file={conf_file}"], timeout=5)
        if rc_test != 0:
            return False, f"dnsmasq config invalid for {iface}: {err_test}"

        # Launch dnsmasq in foreground-less daemon mode managed via pid-file
        rc, _, err = _run_cmd([dnsmasq_bin, f"--conf-file={conf_file}"], timeout=8)
        if rc != 0:
            return False, f"Failed to start dnsmasq DHCP server on {iface}: {err}"
        return True, f"Started DHCP server on {iface}"

    @staticmethod
    def parse_dnsmasq_leases(text: str, iface: str, reservations: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        reserved_macs = {r["mac"].strip().lower() for r in (reservations or [])}
        leases: list[dict[str, Any]] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 4:
                continue
            expiry_raw, mac, ip_addr, hostname = parts[0], parts[1].lower(), parts[2], parts[3]
            expires_at: str | None = None
            try:
                epoch = int(expiry_raw)
                if epoch > 0:
                    expires_at = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
            except ValueError:
                expires_at = None
            leases.append(
                {
                    "interface": iface,
                    "mac": mac,
                    "ip": ip_addr,
                    "hostname": "" if hostname == "*" else hostname,
                    "expires_at": expires_at,
                    "is_static": mac in reserved_macs,
                }
            )
        return leases

    async def get_dhcp_leases(self, interface: str | None = None) -> dict[str, list[dict[str, Any]]]:
        bcfg = self.get_config()
        if self._mock:
            out: dict[str, list[dict[str, Any]]] = {}
            for if_name, icfg in bcfg.get("interfaces", {}).items():
                if interface and if_name != interface:
                    continue
                if icfg.get("mode") == "router" and icfg.get("dhcp"):
                    res_macs = {r["mac"].lower() for r in icfg["dhcp"].get("reservations", [])}
                    base = copy.deepcopy(self._mock_leases.get(if_name, []))
                    # Adapt mock lease IPs to the configured gateway subnet for realism
                    gw_parts = icfg["dhcp"]["gateway_ip"].split(".")
                    if len(gw_parts) == 4:
                        prefix3 = ".".join(gw_parts[:3])
                        for idx, item in enumerate(base):
                            if not item["ip"].startswith(prefix3 + "."):
                                item["ip"] = f"{prefix3}.{101 + idx}"
                            item["is_static"] = item["mac"].lower() in res_macs
                    # Also surface reserved entries not already in base
                    seen_macs = {b["mac"].lower() for b in base}
                    for r in icfg["dhcp"].get("reservations", []):
                        if r["mac"].lower() not in seen_macs:
                            base.append(
                                {
                                    "interface": if_name,
                                    "mac": r["mac"].lower(),
                                    "ip": r["ip"],
                                    "hostname": r.get("hostname", ""),
                                    "expires_at": None,
                                    "is_static": True,
                                }
                            )
                    out[if_name] = base

            wifi = bcfg.get("wifi", {})
            w_if = wifi.get("interface", "wlan0")
            if wifi.get("mode") == "ap" and self.has_wifi_hardware(w_if) and (not interface or interface == w_if):
                res_macs = {r["mac"].lower() for r in (wifi.get("ap_dhcp") or {}).get("reservations", [])}
                base = copy.deepcopy(self._mock_leases.get(w_if, []))
                for item in base:
                    item["is_static"] = item["mac"].lower() in res_macs
                out[w_if] = base
            return out

        def _read_sync() -> dict[str, list[dict[str, Any]]]:
            result: dict[str, list[dict[str, Any]]] = {}
            targets: list[tuple[str, list[dict[str, Any]]]] = []
            for if_name, icfg in bcfg.get("interfaces", {}).items():
                if icfg.get("mode") == "router" and icfg.get("dhcp") and self.network.interface_exists(if_name):
                    targets.append((if_name, icfg["dhcp"].get("reservations", [])))
            wifi = bcfg.get("wifi", {})
            w_if = wifi.get("interface", "wlan0")
            if wifi.get("mode") == "ap" and wifi.get("ap_dhcp") and self.has_wifi_hardware(w_if) and self.network.interface_exists(w_if):
                targets.append((w_if, wifi["ap_dhcp"].get("reservations", [])))

            for if_name, reservations in targets:
                if interface and if_name != interface:
                    continue
                lease_file = LEASE_DIR / f"dnsmasq-{if_name}.leases"
                if lease_file.is_file():
                    text = lease_file.read_text(encoding="utf-8", errors="ignore")
                    result[if_name] = self.parse_dnsmasq_leases(text, if_name, reservations)
                else:
                    result[if_name] = []
            return result

        return await asyncio.to_thread(_read_sync)

    # ── NAT, Firewall & Policy Routing Engine ─────────────────────────────
    def _collect_router_interfaces(self, bcfg: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        routers: list[tuple[str, dict[str, Any]]] = []
        for if_name, icfg in bcfg.get("interfaces", {}).items():
            if icfg.get("mode") == "router" and icfg.get("dhcp"):
                if not self._mock and not self.network.interface_exists(if_name):
                    continue
                routers.append((if_name, icfg["dhcp"]))
        wifi = bcfg.get("wifi", {})
        w_if = wifi.get("interface", "wlan0")
        if wifi.get("mode") == "ap" and wifi.get("ap_dhcp"):
            if self.has_wifi_hardware(w_if) and (self._mock or self.network.interface_exists(w_if)):
                routers.append((w_if, wifi["ap_dhcp"]))
        return routers

    def build_nat_firewall_commands(
        self,
        bcfg: dict[str, Any],
        routes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Build deterministic iptables & ip-rule commands (pure function for easy unit testing)."""
        routers = self._collect_router_interfaces(bcfg)
        plan = self.compute_wan_metrics(bcfg)
        enabled_wans = [name for name, info in plan.items() if info["enabled"]]

        # Gateway lookup per WAN device from current kernel routes
        wan_gateway: dict[str, str] = {}
        for r in routes:
            if r.get("dst") == "default" and r.get("dev"):
                wan_gateway[r["dev"]] = r.get("gateway", "")

        needs_ip_forward = any(
            dhcp.get("internet_mode", "isolated") in ("auto_wan", "pin_wan")
            for _, dhcp in routers
        )

        iptables_cmds: list[list[str]] = [
            ["iptables", "-N", "IRIV_FORWARD"],
            ["iptables", "-F", "IRIV_FORWARD"],
            ["iptables", "-t", "nat", "-N", "IRIV_POSTROUTING"],
            ["iptables", "-t", "nat", "-F", "IRIV_POSTROUTING"],
        ]

        policy_rules: list[dict[str, Any]] = []
        pin_idx = 0

        for lan_if, dhcp in routers:
            subnet = str(ipaddress.IPv4Interface(f"{dhcp['gateway_ip']}/{int(dhcp.get('prefix_length', 24))}").network)
            inet_mode = dhcp.get("internet_mode", "isolated")

            if inet_mode == "isolated":
                iptables_cmds.append(["iptables", "-A", "IRIV_FORWARD", "-i", lan_if, "-j", "DROP"])
            elif inet_mode == "auto_wan":
                iptables_cmds.append(
                    ["iptables", "-A", "IRIV_FORWARD", "-o", lan_if, "-m", "conntrack", "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT"]
                )
                for wan_if in enabled_wans:
                    if wan_if == lan_if:
                        continue
                    iptables_cmds.append(["iptables", "-A", "IRIV_FORWARD", "-i", lan_if, "-o", wan_if, "-j", "ACCEPT"])
                    iptables_cmds.append(
                        ["iptables", "-t", "nat", "-A", "IRIV_POSTROUTING", "-s", subnet, "-o", wan_if, "-j", "MASQUERADE"]
                    )
                # Prevent lateral leak to non-WAN / other isolated LAN interfaces
                iptables_cmds.append(["iptables", "-A", "IRIV_FORWARD", "-i", lan_if, "-j", "DROP"])
            elif inet_mode == "pin_wan":
                pinned_key = dhcp.get("pinned_wan", "")
                pinned_if = self.resolve_wan_interface_name(pinned_key)
                if pinned_if and pinned_if != lan_if:
                    iptables_cmds.append(
                        ["iptables", "-A", "IRIV_FORWARD", "-i", pinned_if, "-o", lan_if, "-m", "conntrack", "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT"]
                    )
                    iptables_cmds.append(["iptables", "-A", "IRIV_FORWARD", "-i", lan_if, "-o", pinned_if, "-j", "ACCEPT"])
                    iptables_cmds.append(
                        ["iptables", "-t", "nat", "-A", "IRIV_POSTROUTING", "-s", subnet, "-o", pinned_if, "-j", "MASQUERADE"]
                    )
                    table_id = POLICY_TABLE_BASE + pin_idx
                    pref = POLICY_RULE_PIN_BASE + pin_idx
                    pin_idx += 1
                    policy_rules.append(
                        {
                            "lan_if": lan_if,
                            "subnet": subnet,
                            "pinned_if": pinned_if,
                            "pinned_gw": wan_gateway.get(pinned_if, ""),
                            "table_id": table_id,
                            "pref": pref,
                        }
                    )
                # Drop any spillover to non-pinned interfaces (e.g. never leak onto 4G)
                iptables_cmds.append(["iptables", "-A", "IRIV_FORWARD", "-i", lan_if, "-j", "DROP"])

        return {
            "needs_ip_forward": needs_ip_forward,
            "iptables_cmds": iptables_cmds,
            "policy_rules": policy_rules,
        }

    def _rebuild_nat_and_policy_routing_sync(self, bcfg: dict[str, Any]) -> None:
        if self._mock:
            return
        routes = self.network._get_linux_routes_sync()
        plan = self.build_nat_firewall_commands(bcfg, routes)

        # 1. Kernel IP forwarding
        if plan["needs_ip_forward"]:
            _run_cmd(["sysctl", "-w", "net.ipv4.ip_forward=1"])
            try:
                SYSCTL_FILE.parent.mkdir(parents=True, exist_ok=True)
                SYSCTL_FILE.write_text("# Managed by IRIV Manager\nnet.ipv4.ip_forward=1\n", encoding="utf-8")
            except Exception:
                pass

        # 2. iptables custom chains (idempotent jump insertion)
        if shutil.which("iptables"):
            for cmd in plan["iptables_cmds"]:
                # Creating an existing chain returns 1, which is expected and safe
                _run_cmd(cmd)
            rc_chk_f, _, _ = _run_cmd(["iptables", "-C", "FORWARD", "-j", "IRIV_FORWARD"])
            if rc_chk_f != 0:
                _run_cmd(["iptables", "-I", "FORWARD", "1", "-j", "IRIV_FORWARD"])
            rc_chk_n, _, _ = _run_cmd(["iptables", "-t", "nat", "-C", "POSTROUTING", "-j", "IRIV_POSTROUTING"])
            if rc_chk_n != 0:
                _run_cmd(["iptables", "-t", "nat", "-I", "POSTROUTING", "1", "-j", "IRIV_POSTROUTING"])

        # 3. Clean old IRIV policy rules (pref 900 and 1001..1020) and rebuild for Pin-WAN
        _run_cmd(["ip", "rule", "del", "pref", str(POLICY_RULE_MAIN_PREF)])
        for idx in range(20):
            _run_cmd(["ip", "rule", "del", "pref", str(POLICY_RULE_PIN_BASE + idx)])
            _run_cmd(["ip", "route", "flush", "table", str(POLICY_TABLE_BASE + idx)])

        if plan["policy_rules"]:
            # Ensure local/connected subnet routes from 'main' win before pinned default route
            _run_cmd(["ip", "rule", "add", "pref", str(POLICY_RULE_MAIN_PREF), "lookup", "main", "suppress_prefixlength", "0"])
            for rule in plan["policy_rules"]:
                tbl = str(rule["table_id"])
                if rule["pinned_gw"]:
                    _run_cmd(["ip", "route", "replace", "default", "via", rule["pinned_gw"], "dev", rule["pinned_if"], "table", tbl])
                else:
                    _run_cmd(["ip", "route", "replace", "default", "dev", rule["pinned_if"], "table", tbl])
                _run_cmd(["ip", "rule", "add", "pref", str(rule["pref"]), "from", rule["subnet"], "lookup", tbl])

    # ── Node-RED Hotspot Conflict Detector & Safe Takeover ────────────────
    def _find_nodered_flow_files(self) -> list[Path]:
        found: list[Path] = []
        for pattern in self._nodered_globs:
            for match in sorted(glob.glob(pattern)):
                p = Path(match)
                if not p.is_file():
                    continue
                name = p.name.lower()
                if "_cred.json" in name or ".iriv-backup-" in name or name.endswith(".bak"):
                    continue
                if p not in found:
                    found.append(p)
        return found

    def inspect_nodered_hotspot(self) -> dict[str, Any]:
        bcfg = self.get_config()
        saved_tr = bcfg.get("nodered_takeover", {})

        if self._mock:
            mock_svc_active = (
                bool(self._mock_nodered_active_provider())
                if callable(self._mock_nodered_active_provider)
                else True
            )
            if self._mock_nodered_taken_over or saved_tr.get("taken_over"):
                return {
                    "detected": True,
                    "active_conflict": False,
                    "taken_over": True,
                    "flows_path": "/home/pi/.node-red/flows.json",
                    "backup_path": self._mock_nodered_backup or saved_tr.get("backup_path") or "/home/pi/.node-red/flows.json.iriv-backup-mock.json",
                    "nodered_service_active": mock_svc_active,
                    "matched_nodes": [
                        {
                            "id": "iriv-hotspot-exec-01",
                            "name": "Start WiFi Hotspot",
                            "tab_name": "MISC",
                            "command": "sudo nmcli device wifi hotspot ssid iriv password iriv1234",
                            "disabled": True,
                        }
                    ],
                }
            return {
                "detected": True,
                "active_conflict": mock_svc_active,
                "taken_over": not mock_svc_active,
                "flows_path": "/home/pi/.node-red/flows.json",
                "backup_path": "",
                "nodered_service_active": mock_svc_active,
                "matched_nodes": [
                    {
                        "id": "iriv-hotspot-exec-01",
                        "name": "Start WiFi Hotspot",
                        "tab_name": "MISC",
                        "command": "sudo nmcli device wifi hotspot ssid iriv password iriv1234",
                        "disabled": False,
                    }
                ],
            }

        flow_files = self._find_nodered_flow_files()
        rc_svc, out_svc, _ = _run_cmd(["systemctl", "is-active", "nodered.service"], timeout=5)
        svc_active = rc_svc == 0 and out_svc.strip() == "active"

        for fpath in flow_files:
            try:
                nodes = json.loads(fpath.read_text(encoding="utf-8"))
                if not isinstance(nodes, list):
                    continue
            except Exception:
                continue

            tab_names = {
                str(n.get("id")): str(n.get("label") or n.get("name") or "")
                for n in nodes
                if isinstance(n, dict) and n.get("type") == "tab"
            }

            matched: list[dict[str, Any]] = []
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                if node.get("type") != "exec":
                    continue
                cmd_str = " ".join(str(node.get(k) or "") for k in ("command", "cmd", "addpay")).strip()
                if HOTSPOT_CMD_PATTERN.search(cmd_str):
                    matched.append(
                        {
                            "id": str(node.get("id", "")),
                            "name": str(node.get("name") or "Hotspot Exec"),
                            "tab_name": tab_names.get(str(node.get("z", "")), ""),
                            "command": cmd_str,
                            "disabled": bool(node.get("d", False)),
                        }
                    )

            if matched:
                active_conflict = svc_active and any(not m["disabled"] for m in matched)
                return {
                    "detected": True,
                    "active_conflict": active_conflict,
                    "taken_over": not active_conflict,
                    "flows_path": str(fpath),
                    "backup_path": saved_tr.get("backup_path", ""),
                    "nodered_service_active": svc_active,
                    "matched_nodes": matched,
                }

        return {
            "detected": False,
            "active_conflict": False,
            "taken_over": bool(saved_tr.get("taken_over", False)),
            "flows_path": saved_tr.get("flows_path", ""),
            "backup_path": saved_tr.get("backup_path", ""),
            "nodered_service_active": svc_active,
            "matched_nodes": [],
        }

    async def takeover_nodered_hotspot(self) -> dict[str, Any]:
        bcfg = self.get_config()
        if self._mock:
            self._mock_nodered_taken_over = True
            self._mock_nodered_backup = "/home/pi/.node-red/flows.json.iriv-backup-mock.json"
            bcfg["nodered_takeover"] = {
                "taken_over": True,
                "flows_path": "/home/pi/.node-red/flows.json",
                "backup_path": self._mock_nodered_backup,
                "disabled_node_ids": ["iriv-hotspot-exec-01"],
                "taken_over_at": datetime.now(timezone.utc).isoformat(),
            }
            self.save_config(bcfg)
            self.db.add_log("INFO", "NETWORK", "[MOCK] Took over wlan0 AP control from Node-RED MISC flow")
            return {
                "ok": True,
                "message": "[MOCK] Backed up flows.json and disabled Node-RED hotspot node. IRIV Manager now controls wlan0 AP.",
                "status": self.inspect_nodered_hotspot(),
            }

        res = await asyncio.to_thread(self._takeover_nodered_sync, bcfg)
        self.db.add_log("INFO" if res["ok"] else "ERROR", "NETWORK", res["message"], res.get("details") or {})
        return res

    def _takeover_nodered_sync(self, bcfg: dict[str, Any]) -> dict[str, Any]:
        info = self.inspect_nodered_hotspot()
        if not info["detected"] or not info["flows_path"]:
            return {
                "ok": True,
                "message": "No conflicting Node-RED hotspot node found; IRIV Manager can manage wlan0 directly.",
                "status": info,
            }

        fpath = Path(info["flows_path"])
        try:
            st = fpath.stat()
            raw_text = fpath.read_text(encoding="utf-8")
            nodes = json.loads(raw_text)
        except Exception as exc:
            return {"ok": False, "message": f"Failed to read Node-RED flows file {fpath}: {exc}", "status": info}

        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup_path = fpath.with_name(f"{fpath.name}.iriv-backup-{ts}.json")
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

        tmp_path = fpath.with_name(f".{fpath.name}.iriv-tmp")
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

        bcfg["nodered_takeover"] = {
            "taken_over": True,
            "flows_path": str(fpath),
            "backup_path": str(backup_path),
            "disabled_node_ids": disabled_ids,
            "taken_over_at": datetime.now(timezone.utc).isoformat(),
        }
        self.save_config(bcfg)

        return {
            "ok": True,
            "message": (
                f"Disabled {len(disabled_ids)} Node-RED hotspot node(s), saved backup to {backup_path.name}"
                + (" and restarted nodered.service" if restarted else "")
            ),
            "details": {"flows_path": str(fpath), "backup_path": str(backup_path), "disabled_ids": disabled_ids},
            "status": self.inspect_nodered_hotspot(),
        }

    async def restore_nodered_hotspot(self) -> dict[str, Any]:
        bcfg = self.get_config()
        if self._mock:
            self._mock_nodered_taken_over = False
            self._mock_nodered_backup = ""
            bcfg["nodered_takeover"] = copy.deepcopy(DEFAULT_BOARD_NETWORK_CONFIG["nodered_takeover"])
            self.save_config(bcfg)
            self.db.add_log("INFO", "NETWORK", "[MOCK] Restored Node-RED flows.json backup")
            return {
                "ok": True,
                "message": "[MOCK] Restored Node-RED hotspot flow from backup",
                "status": self.inspect_nodered_hotspot(),
            }

        res = await asyncio.to_thread(self._restore_nodered_sync, bcfg)
        self.db.add_log("INFO" if res["ok"] else "ERROR", "NETWORK", res["message"])
        return res

    def _restore_nodered_sync(self, bcfg: dict[str, Any]) -> dict[str, Any]:
        tr = bcfg.get("nodered_takeover", {})
        fpath = Path(tr.get("flows_path") or "")
        bpath = Path(tr.get("backup_path") or "")
        if not tr.get("flows_path") or not tr.get("backup_path") or not bpath.is_file():
            return {"ok": False, "message": "No Node-RED backup file found to restore"}

        try:
            st = fpath.stat() if fpath.exists() else bpath.stat()
            shutil.copy2(bpath, fpath)
            if hasattr(os, "chown"):
                os.chown(fpath, st.st_uid, st.st_gid)
        except Exception as exc:
            return {"ok": False, "message": f"Failed to restore Node-RED backup: {exc}"}

        _run_cmd(["systemctl", "restart", "nodered.service"], timeout=20)
        bcfg["nodered_takeover"] = copy.deepcopy(DEFAULT_BOARD_NETWORK_CONFIG["nodered_takeover"])
        self.save_config(bcfg)
        return {
            "ok": True,
            "message": f"Restored {fpath.name} from {bpath.name} and restarted nodered.service",
            "status": self.inspect_nodered_hotspot(),
        }

    # ── Wi-Fi (wlan0) 3-Mode Manager (AP / Client / Disabled) ─────────────
    async def scan_wifi_networks(self, iface: str = "wlan0") -> list[dict[str, Any]]:
        if not self.has_wifi_hardware(iface):
            return []
        if self._mock:
            return [
                {"ssid": "Factory-Office-5G", "signal": 88, "security": "WPA2", "in_use": self._mock_wifi_connected_ssid == "Factory-Office-5G", "freq": "5180 MHz"},
                {"ssid": "Plant-OT-WiFi", "signal": 74, "security": "WPA2", "in_use": self._mock_wifi_connected_ssid == "Plant-OT-WiFi", "freq": "2437 MHz"},
                {"ssid": "Cytron-Lab-Guest", "signal": 61, "security": "WPA2", "in_use": self._mock_wifi_connected_ssid == "Cytron-Lab-Guest", "freq": "2412 MHz"},
                {"ssid": "Mobile-Hotspot", "signal": 52, "security": "WPA2 WPA3", "in_use": self._mock_wifi_connected_ssid == "Mobile-Hotspot", "freq": "2462 MHz"},
            ]

        def _scan_sync() -> list[dict[str, Any]]:
            if not shutil.which("nmcli"):
                return []
            _run_cmd(["nmcli", "radio", "wifi", "on"], timeout=5)
            rc, out, _ = _run_cmd(
                ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list", "ifname", iface, "--rescan", "yes"],
                timeout=15,
            )
            if rc != 0:
                return []
            by_ssid: dict[str, dict[str, Any]] = {}
            for line in out.splitlines():
                parts = line.split(":")
                if len(parts) < 5:
                    continue
                in_use = parts[0].strip() == "*"
                ssid = parts[1].strip()
                if not ssid:
                    continue
                try:
                    sig = int(parts[2].strip())
                except ValueError:
                    sig = 0
                security = parts[3].strip() or "OPEN"
                freq = parts[4].strip()
                prev = by_ssid.get(ssid)
                if prev is None or sig > prev["signal"] or in_use:
                    by_ssid[ssid] = {
                        "ssid": ssid,
                        "signal": sig,
                        "security": security,
                        "in_use": in_use or (prev["in_use"] if prev else False),
                        "freq": freq,
                    }
            return sorted(by_ssid.values(), key=lambda x: (-int(x["in_use"]), -int(x["signal"])))

        return await asyncio.to_thread(_scan_sync)

    async def apply_wifi_config(self, wifi_data: dict[str, Any]) -> dict[str, Any]:
        bcfg = self.get_config()
        merged_wifi = _deep_merge_defaults(bcfg.get("wifi", DEFAULT_BOARD_NETWORK_CONFIG["wifi"]), wifi_data)
        w_if = merged_wifi.get("interface", "wlan0")

        if not self.has_wifi_hardware(w_if):
            return {
                "ok": False,
                "message": "No Wi-Fi hardware detected on this board",
                "wifi": bcfg.get("wifi", DEFAULT_BOARD_NETWORK_CONFIG["wifi"]),
            }

        bcfg["wifi"] = merged_wifi

        # Auto-sync wlan0 WAN priority flag based on mode
        for item in bcfg.get("wan_priority", []):
            if item["interface"] == w_if:
                item["enabled"] = merged_wifi["mode"] == "client"
        self.save_config(bcfg)

        if self._mock:
            if merged_wifi["mode"] == "client":
                self._mock_wifi_connected_ssid = merged_wifi.get("client_ssid", "")
                self._mock_wifi_ip = "192.168.100.42"
            elif merged_wifi["mode"] == "ap":
                self._mock_wifi_connected_ssid = ""
                self._mock_wifi_ip = (merged_wifi.get("ap_dhcp") or {}).get("gateway_ip", "10.42.0.1")
            else:
                self._mock_wifi_connected_ssid = ""
                self._mock_wifi_ip = ""

            self.db.add_log(
                "INFO",
                "NETWORK",
                f"[MOCK] Applied Wi-Fi mode '{merged_wifi['mode']}' on {w_if}",
                {"interface": w_if, "mode": merged_wifi["mode"]},
            )
            return {
                "ok": True,
                "message": f"[MOCK] Applied Wi-Fi mode '{merged_wifi['mode'].upper()}' on {w_if}",
                "wifi": merged_wifi,
            }

        res = await asyncio.to_thread(self._apply_wifi_linux_sync, merged_wifi, bcfg)
        self.db.add_log(
            "INFO" if res["ok"] else "ERROR",
            "NETWORK",
            res["message"],
            {"interface": w_if, "mode": merged_wifi["mode"]},
        )
        return res

    def _apply_wifi_linux_sync(self, wcfg: dict[str, Any], bcfg: dict[str, Any]) -> dict[str, Any]:
        iface = wcfg.get("interface", "wlan0")
        mode = wcfg.get("mode", "ap")
        ap_conn = "iriv-wifi-ap"

        if not self.has_wifi_hardware(iface):
            return {"ok": False, "message": "No Wi-Fi hardware detected on this board", "wifi": wcfg}

        if not shutil.which("nmcli"):
            return {"ok": False, "message": "nmcli (NetworkManager) is required to configure Wi-Fi"}

        # Stop any managed dnsmasq on wlan0 first
        self._stop_dnsmasq_sync(iface)

        # Tear down stock Cytron "Hotspot" connection if present so it doesn't collide
        _run_cmd(["nmcli", "connection", "down", "Hotspot"], timeout=8)
        _run_cmd(["nmcli", "connection", "modify", "Hotspot", "connection.autoconnect", "no"], timeout=5)

        if mode == "disabled":
            _run_cmd(["nmcli", "connection", "down", ap_conn], timeout=8)
            _run_cmd(["nmcli", "connection", "modify", ap_conn, "connection.autoconnect", "no"], timeout=5)
            _run_cmd(["nmcli", "device", "disconnect", iface], timeout=8)
            _run_cmd(["nmcli", "radio", "wifi", "off"], timeout=8)
            self._rebuild_nat_and_policy_routing_sync(bcfg)
            return {"ok": True, "message": f"Disabled Wi-Fi ({iface}) and stopped Access Point", "wifi": wcfg}

        _run_cmd(["nmcli", "radio", "wifi", "on"], timeout=8)

        if mode == "client":
            _run_cmd(["nmcli", "connection", "down", ap_conn], timeout=8)
            _run_cmd(["nmcli", "connection", "modify", ap_conn, "connection.autoconnect", "no"], timeout=5)
            ssid = wcfg.get("client_ssid", "").strip()
            pw = wcfg.get("client_password", "")
            cmd = ["nmcli", "device", "wifi", "connect", ssid, "ifname", iface]
            if pw:
                cmd.extend(["password", pw])
            rc, _, err = _run_cmd(cmd, timeout=25)
            if rc != 0:
                return {"ok": False, "message": f"Failed to connect {iface} to '{ssid}': {err}", "wifi": wcfg}

            # Apply WAN metric to newly connected Wi-Fi profile
            plan = self.compute_wan_metrics(bcfg)
            metric = int(plan.get(iface, {}).get("metric", 300))
            self._apply_iface_metric_sync(iface, metric, wan_enabled=True, is_cellular=False)
            self._rebuild_nat_and_policy_routing_sync(bcfg)
            return {"ok": True, "message": f"Connected {iface} to Wi-Fi '{ssid}' (metric={metric})", "wifi": wcfg}

        # mode == "ap"
        ap_dhcp = wcfg["ap_dhcp"]
        cidr = f"{ap_dhcp['gateway_ip']}/{int(ap_dhcp.get('prefix_length', 24))}"
        ssid = wcfg.get("ap_ssid", "iriv").strip()
        pw = wcfg.get("ap_password", "")
        band = wcfg.get("ap_band", "bg")
        channel = int(wcfg.get("ap_channel", 6))

        # Disconnect any active client Wi-Fi before bringing up AP
        _run_cmd(["nmcli", "device", "disconnect", iface], timeout=8)

        # Create or update dedicated NM AP profile
        rc_ex, _, _ = _run_cmd(["nmcli", "connection", "show", ap_conn], timeout=5)
        if rc_ex != 0:
            _run_cmd(
                [
                    "nmcli", "connection", "add", "type", "wifi",
                    "ifname", iface, "con-name", ap_conn,
                    "autoconnect", "yes", "ssid", ssid,
                ],
                timeout=10,
            )

        mod_cmd = [
            "nmcli", "connection", "modify", ap_conn,
            "connection.autoconnect", "yes",
            "802-11-wireless.mode", "ap",
            "802-11-wireless.ssid", ssid,
            "802-11-wireless.band", band,
            "802-11-wireless.channel", str(channel),
            "ipv4.method", "manual",
            "ipv4.addresses", cidr,
            "ipv4.gateway", "",
            "ipv4.never-default", "yes",
            "ipv6.method", "ignore",
        ]
        if pw:
            mod_cmd.extend(["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", pw])
        else:
            mod_cmd.extend(["wifi-sec.key-mgmt", ""])

        rc_m, _, err_m = _run_cmd(mod_cmd, timeout=10)
        if rc_m != 0:
            return {"ok": False, "message": f"Failed to configure AP profile: {err_m}", "wifi": wcfg}

        rc_up, _, err_up = _run_cmd(["nmcli", "connection", "up", ap_conn], timeout=20)
        if rc_up != 0:
            return {"ok": False, "message": f"Failed to start Access Point '{ssid}' on {iface}: {err_up}", "wifi": wcfg}

        ok_dm, msg_dm = self._start_dnsmasq_sync(iface, ap_dhcp)
        if not ok_dm:
            return {"ok": False, "message": msg_dm, "wifi": wcfg}

        self._rebuild_nat_and_policy_routing_sync(bcfg)
        return {
            "ok": True,
            "message": f"Started Access Point '{ssid}' on {iface} ({cidr})",
            "wifi": wcfg,
        }

    # ── Boot / Startup Restoration & Shutdown ─────────────────────────────
    async def restore_saved_state(self) -> None:
        """Restore DHCP servers, NAT/Policy rules, and custom static routes on service startup (hardware mode)."""
        if self._mock:
            return
        await asyncio.to_thread(self._restore_saved_state_sync)

    def _restore_saved_state_sync(self) -> None:
        bcfg = self.get_config()
        # Start dnsmasq for any router Ethernet ports
        for if_name, icfg in bcfg.get("interfaces", {}).items():
            if icfg.get("mode") == "router" and icfg.get("dhcp") and self.network.interface_exists(if_name):
                self._start_dnsmasq_sync(if_name, icfg["dhcp"])

        # Start dnsmasq for wlan0 AP if configured and IRIV Manager has taken over (or no conflict)
        wifi = bcfg.get("wifi", {})
        w_if = wifi.get("interface", "wlan0")
        if wifi.get("mode") == "ap" and wifi.get("ap_dhcp") and self.network.interface_exists(w_if):
            nr = self.inspect_nodered_hotspot()
            if not nr.get("active_conflict"):
                self._start_dnsmasq_sync(w_if, wifi["ap_dhcp"])

        # Reapply static routes
        for route in bcfg.get("static_routes", []):
            if self.network.interface_exists(route.get("interface", "")):
                self._apply_single_static_route_sync(route)

        # Rebuild NAT & Policy Routing chains
        self._rebuild_nat_and_policy_routing_sync(bcfg)

    async def shutdown(self) -> None:
        if self._mock:
            return
        def _stop_all() -> None:
            for if_name in list(self._dnsmasq_procs.keys()):
                self._stop_dnsmasq_sync(if_name)
        await asyncio.to_thread(_stop_all)
