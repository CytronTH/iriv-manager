"""Linux network interface, Multi-Mode Cellular (QMI/MBIM/ECM/RNDIS), Static IP, DNS, and failover routing manager."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

DRIVER_TO_USB_MODE: dict[str, str] = {
    "qmi_wwan": "QMI",
    "qmi_wwan_q": "QMI",
    "cdc_mbim": "MBIM",
    "cdc_ether": "ECM",
    "cdc_ncm": "ECM",
    "rndis_host": "RNDIS",
}

KNOWN_MODEM_VIDS: set[str] = {"2c7c", "1e0e", "12d1", "1199", "05c6", "2dee", "19d2"}
GENERIC_USB_NET_DRIVERS: set[str] = {"cdc_ether", "cdc_ncm", "rndis_host"}
SYS_CLASS_NET = Path("/sys/class/net")

USB_MODE_DEFAULT_IFACE: dict[str, str] = {
    "QMI": "wwan0",
    "MBIM": "wwan0",
    "ECM": "usb0",
    "RNDIS": "usb0",
}

QMI_STATE_FILE = Path("/run/iriv-manager-qmi.json")


def _read_netdev_usb_vid(iface: str) -> str:
    """Walk /sys/class/net/<iface>/device parents (up to 4 levels) for USB idVendor."""
    if not iface:
        return ""
    dev_path = SYS_CLASS_NET / iface / "device"
    if not dev_path.exists():
        return ""
    try:
        cur = dev_path.resolve()
    except Exception:
        cur = dev_path
    for _ in range(5):
        vid_file = cur / "idVendor"
        try:
            if vid_file.is_file():
                return vid_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
        except Exception:
            pass
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return ""


def _run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


class NetworkManagerAdapter:
    """Manages Raspberry Pi OS cellular/ethernet interfaces across QMI, MBIM, ECM, and RNDIS modes."""

    @staticmethod
    def _detect_backend(mock: bool = False) -> str:
        """Select 'nmcli' only when NetworkManager is installed AND actively running."""
        if mock:
            return "mock"
        if shutil.which("nmcli"):
            rc, out, _ = _run_cmd(["nmcli", "-t", "-f", "RUNNING", "general"], timeout=5)
            if rc == 0 and out.strip().lower() == "running":
                return "nmcli"
        return "ip"

    def __init__(self, mock: bool = False) -> None:
        self.mock = mock
        self._backend: str = self._detect_backend(mock=mock)
        self._qmi_sessions: dict[str, dict[str, str]] = self._load_qmi_state()
        self.board_state_provider: Any = None
        # Mock state
        self._mock_started = time.monotonic()
        self._mock_rx_bytes = 12_450_320
        self._mock_tx_bytes = 4_820_110
        self._mock_eth_connected = True
        self._mock_cellular_up = True
        self._mock_outage = False
        self._mock_usb_mode = "ECM"
        self._mock_carrier_ip = "100.84.215.42"
        self._mock_carrier_gw = "100.84.215.1"
        self._mock_config: dict[str, Any] = {
            "cellular_interface": "usb0",
            "ip_mode": "dhcp",
            "static_ip": "",
            "prefix_length": 24,
            "gateway": "",
            "dns_primary": "8.8.8.8",
            "dns_secondary": "1.1.1.1",
            "routing_mode": "eth_primary",
            "eth_interface": "eth0",
            "eth_metric": 100,
            "cellular_metric": 400,
        }

    @property
    def backend_name(self) -> str:
        return self._backend

    @staticmethod
    def _load_qmi_state() -> dict[str, dict[str, str]]:
        try:
            if QMI_STATE_FILE.is_file():
                data = json.loads(QMI_STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_qmi_state(self) -> None:
        try:
            QMI_STATE_FILE.write_text(json.dumps(self._qmi_sessions), encoding="utf-8")
        except Exception:
            pass

    def set_mock_state(
        self,
        *,
        carrier_ip: str | None = None,
        cellular_up: bool | None = None,
        outage: bool | None = None,
        eth_connected: bool | None = None,
        usb_mode: str | None = None,
    ) -> None:
        if carrier_ip is not None:
            self._mock_carrier_ip = carrier_ip
            parts = carrier_ip.split(".")
            if len(parts) == 4:
                self._mock_carrier_gw = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
        if cellular_up is not None:
            self._mock_cellular_up = cellular_up
        if outage is not None:
            self._mock_outage = outage
        if eth_connected is not None:
            self._mock_eth_connected = eth_connected
        if usb_mode is not None:
            self._mock_usb_mode = usb_mode.upper()

    def sync_config(self, cfg: dict[str, Any]) -> None:
        self._mock_config = dict(cfg)

    def _effective_metrics(self, cfg: dict[str, Any]) -> tuple[int, int]:
        mode = cfg.get("routing_mode", "eth_primary")
        if mode == "eth_primary":
            return 100, 400
        if mode == "cellular_primary":
            return 400, 100
        return int(cfg.get("eth_metric", 100)), int(cfg.get("cellular_metric", 400))

    # ── Cellular Interface & USB Mode Auto-Detection ──────────────────────
    @staticmethod
    def default_interface_for_mode(usb_mode: str | None) -> str:
        return USB_MODE_DEFAULT_IFACE.get((usb_mode or "").upper(), "usb0")

    def interface_exists(self, iface: str) -> bool:
        if self.mock:
            return True
        return bool(iface) and (SYS_CLASS_NET / iface).exists()

    @staticmethod
    def _read_netdev_driver(iface: str) -> str:
        if not iface:
            return ""
        drv_link = SYS_CLASS_NET / iface / "device" / "driver"
        try:
            if drv_link.exists():
                return drv_link.resolve().name
        except Exception:
            pass
        return ""

    def _classify_interface_role(
        self,
        name: str,
        cell_name: str,
        detected_cell_name: str,
        eth_name: str,
    ) -> str:
        """Classify a Linux netdev role without hijacking USB3 GbE NICs (e.g. EdgeAI eth1)."""
        drv = self._read_netdev_driver(name)
        if name in ("eth0", "eth1"):
            vid = _read_netdev_usb_vid(name)
            if vid in KNOWN_MODEM_VIDS and (name == detected_cell_name or drv in DRIVER_TO_USB_MODE):
                return "cellular"
            return "ethernet"

        if drv in GENERIC_USB_NET_DRIVERS:
            vid = _read_netdev_usb_vid(name)
            if vid in KNOWN_MODEM_VIDS:
                return "cellular"
            if name == eth_name or name.startswith(("eth", "en")):
                return "ethernet"
            return "other"

        if (
            (detected_cell_name and name == detected_cell_name)
            or (cell_name and name == cell_name)
            or name.startswith(("usb", "wwan", "ppp"))
        ):
            return "cellular"
        if name == eth_name or name.startswith(("eth", "en")):
            return "ethernet"
        if name.startswith("wlan"):
            return "wifi"
        return "other"

    def detect_cellular_device(
        self,
        preferred_iface: str | None = None,
        usb_mode_hint: str | None = None,
    ) -> dict[str, Any] | None:
        """Inspect Linux sysfs (or mock state) to locate the active cellular netdev & USB mode."""
        if self.mock:
            mode = (usb_mode_hint or self._mock_usb_mode or "ECM").upper()
            default_iface = self.default_interface_for_mode(mode)
            iface = preferred_iface or default_iface
            # If mode explicitly changed to QMI/MBIM vs ECM/RNDIS, map standard default names
            if mode in ("QMI", "MBIM") and iface == "usb0":
                iface = "wwan0"
            elif mode in ("ECM", "RNDIS") and iface == "wwan0":
                iface = "usb0"
            driver_map = {"QMI": "qmi_wwan", "MBIM": "cdc_mbim", "ECM": "cdc_ether", "RNDIS": "rndis_host"}
            return {
                "interface": iface,
                "mode": mode,
                "driver": driver_map.get(mode, "cdc_ether"),
                "control_device": "/dev/cdc-wdm0" if mode in ("QMI", "MBIM") else None,
            }

        net_root = SYS_CLASS_NET
        if not net_root.is_dir():
            return None

        candidates: list[dict[str, Any]] = []
        fallback_candidates: list[dict[str, Any]] = []
        hint = (usb_mode_hint or "").upper()

        for entry in sorted(net_root.iterdir(), key=lambda p: p.name):
            name = entry.name
            if name == "lo":
                continue

            drv = self._read_netdev_driver(name)
            mode = DRIVER_TO_USB_MODE.get(drv)

            # Generic USB Ethernet drivers (cdc_ether, cdc_ncm, rndis_host) are also used by
            # USB3 GbE NICs (e.g. ASIX/Realtek on IRIV EdgeAI eth1). Require a known modem VID!
            if drv in GENERIC_USB_NET_DRIVERS:
                usb_vid = _read_netdev_usb_vid(name)
                if usb_vid not in KNOWN_MODEM_VIDS:
                    continue

            # Never classify eth0 or eth1 as cellular unless backed by a known USB cellular modem VID
            if name in ("eth0", "eth1"):
                usb_vid = _read_netdev_usb_vid(name)
                if usb_vid not in KNOWN_MODEM_VIDS:
                    continue

            ctrl_dev: str | None = None
            if mode in ("QMI", "MBIM"):
                usbmisc = entry / "device" / "usbmisc"
                if usbmisc.is_dir():
                    wdms = sorted(p.name for p in usbmisc.iterdir() if p.name.startswith("cdc-wdm"))
                    if wdms:
                        ctrl_dev = f"/dev/{wdms[0]}"
                if ctrl_dev is None and Path("/dev/cdc-wdm0").exists():
                    ctrl_dev = "/dev/cdc-wdm0"

            if mode:
                candidates.append(
                    {
                        "interface": name,
                        "mode": mode,
                        "driver": drv,
                        "control_device": ctrl_dev,
                    }
                )
            elif name.startswith(("wwan", "usb", "ppp")):
                inferred = (
                    hint
                    if (name.startswith("wwan") and hint in ("QMI", "MBIM"))
                    or (name.startswith("usb") and hint in ("ECM", "RNDIS"))
                    else ("QMI" if name.startswith("wwan") else "ECM")
                )
                fallback_candidates.append(
                    {
                        "interface": name,
                        "mode": inferred,
                        "driver": drv or "unknown",
                        "control_device": "/dev/cdc-wdm0"
                        if (inferred in ("QMI", "MBIM") and Path("/dev/cdc-wdm0").exists())
                        else None,
                    }
                )

        pool = candidates or fallback_candidates
        if not pool:
            return None

        if preferred_iface:
            for item in pool:
                if item["interface"] == preferred_iface:
                    return item
        if hint:
            for item in pool:
                if item["mode"] == hint:
                    return item
        return pool[0]

    # ── QMI / MBIM Output Parsers (unit-testable) ─────────────────────────
    @staticmethod
    def parse_qmi_start_network(text: str) -> tuple[str | None, str | None]:
        handle = None
        cid = None
        m_h = re.search(r"Packet data handle:\s*'([^']+)'", text, re.IGNORECASE)
        if m_h:
            handle = m_h.group(1).strip()
        m_c = re.search(r"\bCID:\s*'([^']+)'", text, re.IGNORECASE)
        if m_c:
            cid = m_c.group(1).strip()
        return handle, cid

    @staticmethod
    def parse_qmi_current_settings(text: str) -> dict[str, Any]:
        info: dict[str, Any] = {
            "ipv4": "",
            "prefix_length": 24,
            "gateway": "",
            "dns": [],
            "mtu": None,
        }
        m_ip = re.search(r"IPv4 address:\s*([0-9.]+)", text, re.IGNORECASE)
        if m_ip:
            info["ipv4"] = m_ip.group(1).strip()

        m_mask = re.search(r"IPv4 subnet mask:\s*([0-9.]+)", text, re.IGNORECASE)
        if m_mask:
            try:
                info["prefix_length"] = ipaddress.IPv4Network(f"0.0.0.0/{m_mask.group(1).strip()}").prefixlen
            except Exception:
                info["prefix_length"] = 24

        m_gw = re.search(r"IPv4 gateway address:\s*([0-9.]+)", text, re.IGNORECASE)
        if m_gw:
            info["gateway"] = m_gw.group(1).strip()

        dns: list[str] = []
        for pattern in (r"IPv4 primary DNS:\s*([0-9.]+)", r"IPv4 secondary DNS:\s*([0-9.]+)"):
            m_dns = re.search(pattern, text, re.IGNORECASE)
            if m_dns and m_dns.group(1).strip() not in dns:
                dns.append(m_dns.group(1).strip())
        info["dns"] = dns

        m_mtu = re.search(r"\bMTU:\s*(\d+)", text, re.IGNORECASE)
        if m_mtu:
            info["mtu"] = int(m_mtu.group(1))
        return info

    @staticmethod
    def parse_mbim_ip_config(text: str) -> dict[str, Any]:
        info: dict[str, Any] = {
            "ipv4": "",
            "prefix_length": 24,
            "gateway": "",
            "dns": [],
            "mtu": None,
        }
        m_ip = re.search(r"IP\s*\[\d+\]:\s*'([0-9.]+)/(\d+)'", text, re.IGNORECASE)
        if m_ip:
            info["ipv4"] = m_ip.group(1).strip()
            info["prefix_length"] = int(m_ip.group(2))

        m_gw = re.search(r"Gateway:\s*'([0-9.]+)'", text, re.IGNORECASE)
        if m_gw:
            info["gateway"] = m_gw.group(1).strip()

        dns = re.findall(r"DNS\s*\[\d+\]:\s*'([0-9.]+)'", text, re.IGNORECASE)
        info["dns"] = list(dict.fromkeys(dns))

        m_mtu = re.search(r"MTU:\s*'?(\d+)'?", text, re.IGNORECASE)
        if m_mtu:
            info["mtu"] = int(m_mtu.group(1))
        return info

    # ── Interface & Route Queries ─────────────────────────────────────────
    async def get_interfaces(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        if self.mock:
            return self._get_mock_interfaces(cfg)
        return await asyncio.to_thread(self._get_linux_interfaces_sync, cfg)

    def _get_mock_interfaces(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        elapsed = max(1.0, time.monotonic() - self._mock_started)
        if self._mock_cellular_up and not self._mock_outage:
            self._mock_rx_bytes += int(1420 + (elapsed % 9) * 320)
            self._mock_tx_bytes += int(480 + (elapsed % 7) * 140)

        eth_metric, cell_metric = self._effective_metrics(cfg)
        cell_iface = cfg.get("cellular_interface", self.default_interface_for_mode(self._mock_usb_mode))
        eth_iface = cfg.get("eth_interface", "eth0")

        if cfg.get("ip_mode") == "static" and cfg.get("static_ip"):
            cell_ip = cfg["static_ip"]
            cell_prefix = int(cfg.get("prefix_length", 24))
            cell_gw = cfg.get("gateway") or self._mock_carrier_gw
        else:
            cell_ip = self._mock_carrier_ip if self._mock_cellular_up else ""
            cell_prefix = 24
            cell_gw = self._mock_carrier_gw if self._mock_cellular_up else ""

        dns_list = [d for d in (cfg.get("dns_primary"), cfg.get("dns_secondary")) if d]
        overlay = self.board_state_provider(cfg) if callable(self.board_state_provider) else None
        wan_plan = (overlay or {}).get("wan_plan") or {}
        bcfg = (overlay or {}).get("board_config") or {}
        ifaces_cfg = bcfg.get("interfaces") or {}
        wifi_cfg = bcfg.get("wifi") or {}

        if cell_iface in wan_plan:
            cell_metric = int(wan_plan[cell_iface]["metric"])
        if eth_iface in wan_plan:
            eth_metric = int(wan_plan[eth_iface]["metric"])

        # eth0 state according to board config
        eth0_cfg = ifaces_cfg.get(eth_iface, {})
        eth0_mode = eth0_cfg.get("mode", "dhcp_client")
        if eth0_mode == "router" and eth0_cfg.get("dhcp"):
            eth0_ip = eth0_cfg["dhcp"]["gateway_ip"]
            eth0_prefix = int(eth0_cfg["dhcp"].get("prefix_length", 24))
            eth0_gw = ""
            eth0_state = "UP"
            eth0_ip_mode = "router"
        elif eth0_mode == "static" and eth0_cfg.get("static_ip"):
            eth0_ip = eth0_cfg["static_ip"]
            eth0_prefix = int(eth0_cfg.get("prefix_length", 24))
            eth0_gw = eth0_cfg.get("gateway", "")
            eth0_state = "UP" if self._mock_eth_connected else "DOWN"
            eth0_ip_mode = "static"
        else:
            eth0_ip = "192.168.1.50" if self._mock_eth_connected else ""
            eth0_prefix = 24
            eth0_gw = "192.168.1.1" if self._mock_eth_connected else ""
            eth0_state = "UP" if self._mock_eth_connected else "DOWN"
            eth0_ip_mode = "dhcp"

        result: list[dict[str, Any]] = [
            {
                "name": cell_iface,
                "role": "cellular",
                "state": "UP" if self._mock_cellular_up else "DOWN",
                "ipv4": cell_ip,
                "prefix_length": cell_prefix,
                "gateway": cell_gw,
                "dns": dns_list or ["8.8.8.8", "1.1.1.1"],
                "metric": cell_metric,
                "ip_mode": cfg.get("ip_mode", "dhcp"),
                "mac": "02:4a:6c:ec:25:01",
                "rx_bytes": self._mock_rx_bytes,
                "tx_bytes": self._mock_tx_bytes,
            },
            {
                "name": eth_iface,
                "role": "ethernet",
                "state": eth0_state,
                "ipv4": eth0_ip,
                "prefix_length": eth0_prefix,
                "gateway": eth0_gw,
                "dns": ["192.168.1.1", "8.8.8.8"] if self._mock_eth_connected else [],
                "metric": eth_metric,
                "ip_mode": eth0_ip_mode,
                "mac": "d8:3a:dd:4c:10:88",
                "rx_bytes": 84_120_000,
                "tx_bytes": 19_450_000,
            },
        ]

        if overlay is not None:
            # Secondary Ethernet port (eth1 on Cytron IRIV PiControl)
            eth1_cfg = ifaces_cfg.get("eth1", {})
            eth1_mode = eth1_cfg.get("mode", "dhcp_client")
            eth1_metric = int(wan_plan.get("eth1", {}).get("metric", 200))
            if eth1_mode == "router" and eth1_cfg.get("dhcp"):
                eth1_ip = eth1_cfg["dhcp"]["gateway_ip"]
                eth1_prefix = int(eth1_cfg["dhcp"].get("prefix_length", 24))
                eth1_gw = ""
                eth1_state = "UP"
                eth1_ip_mode = "router"
            elif eth1_mode == "static" and eth1_cfg.get("static_ip"):
                eth1_ip = eth1_cfg["static_ip"]
                eth1_prefix = int(eth1_cfg.get("prefix_length", 24))
                eth1_gw = eth1_cfg.get("gateway", "")
                eth1_state = "UP"
                eth1_ip_mode = "static"
            else:
                eth1_ip = overlay.get("eth1_ip", "192.168.50.25") if overlay.get("eth1_connected") else ""
                eth1_prefix = 24
                eth1_gw = overlay.get("eth1_gw", "192.168.50.1") if overlay.get("eth1_connected") else ""
                eth1_state = "UP" if overlay.get("eth1_connected") else "DOWN"
                eth1_ip_mode = "dhcp"

            result.append(
                {
                    "name": "eth1",
                    "role": "ethernet",
                    "state": eth1_state,
                    "ipv4": eth1_ip,
                    "prefix_length": eth1_prefix,
                    "gateway": eth1_gw,
                    "dns": ["8.8.8.8"] if eth1_gw else [],
                    "metric": eth1_metric if eth1_gw else 0,
                    "ip_mode": eth1_ip_mode,
                    "mac": "d8:3a:dd:4c:10:89",
                    "rx_bytes": 16_340_000,
                    "tx_bytes": 4_120_000,
                }
            )

            # Wi-Fi interface (wlan0) — omit when board has no Wi-Fi hardware
            if overlay.get("wifi_available", True):
                w_mode = wifi_cfg.get("mode", "ap")
                w_metric = int(wan_plan.get("wlan0", {}).get("metric", 300))
                if w_mode == "ap":
                    ap_dhcp = wifi_cfg.get("ap_dhcp") or {}
                    w_ip = ap_dhcp.get("gateway_ip", "10.42.0.1")
                    w_prefix = int(ap_dhcp.get("prefix_length", 24))
                    w_gw = ""
                    w_state = "UP"
                    w_ip_mode = "ap"
                elif w_mode == "client":
                    w_ip = overlay.get("wifi_ip") or "192.168.100.42"
                    w_prefix = 24
                    w_gw = "192.168.100.1"
                    w_state = "UP"
                    w_ip_mode = "dhcp"
                else:
                    w_ip = ""
                    w_prefix = 24
                    w_gw = ""
                    w_state = "DOWN"
                    w_ip_mode = "disabled"

                result.append(
                    {
                        "name": "wlan0",
                        "role": "wifi",
                        "state": w_state,
                        "ipv4": w_ip,
                        "prefix_length": w_prefix,
                        "gateway": w_gw,
                        "dns": ["8.8.8.8"] if w_gw else [],
                        "metric": w_metric if w_gw else 0,
                        "ip_mode": w_ip_mode,
                        "mac": "d8:3a:dd:4c:10:9a",
                        "rx_bytes": 5_180_000,
                        "tx_bytes": 2_090_000,
                    }
                )
        return result

    def _read_sys_stat(self, iface: str, stat: str) -> int:
        p = Path(f"/sys/class/net/{iface}/statistics/{stat}")
        try:
            return int(p.read_text(encoding="utf-8").strip())
        except Exception:
            return 0

    def _get_linux_interfaces_sync(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        rc, out, _ = _run_cmd(["ip", "-j", "addr", "show"])
        if rc != 0 or not out:
            return []
        try:
            raw_ifaces = json.loads(out)
        except Exception:
            return []

        routes = self._get_linux_routes_sync()
        route_by_dev: dict[str, dict[str, Any]] = {}
        for r in routes:
            if r.get("dst") == "default" and r.get("dev"):
                route_by_dev[r["dev"]] = r

        detected = self.detect_cellular_device(preferred_iface=cfg.get("cellular_interface"))
        detected_cell_name = detected["interface"] if detected else ""
        cell_name = cfg.get("cellular_interface", "usb0")
        eth_name = cfg.get("eth_interface", "eth0")

        results: list[dict[str, Any]] = []
        for item in raw_ifaces:
            name = item.get("ifname", "")
            if name == "lo":
                continue
            ipv4 = ""
            prefix = 24
            for addr in item.get("addr_info", []):
                if addr.get("family") == "inet":
                    ipv4 = addr.get("local", "")
                    prefix = int(addr.get("prefixlen", 24))
                    break

            role = self._classify_interface_role(
                name=name,
                cell_name=cell_name,
                detected_cell_name=detected_cell_name,
                eth_name=eth_name,
            )

            # Raw-IP wwan interfaces often report operstate UNKNOWN when UP with an IP
            operstate = item.get("operstate", "UNKNOWN")
            flags = item.get("flags", [])
            if operstate == "UNKNOWN" and "UP" in flags and ipv4:
                operstate = "UP"

            route = route_by_dev.get(name, {})
            results.append(
                {
                    "name": name,
                    "role": role,
                    "state": operstate,
                    "ipv4": ipv4,
                    "prefix_length": prefix,
                    "gateway": route.get("gateway", ""),
                    "dns": self._read_resolv_dns(),
                    "metric": route.get("metric", 0),
                    "ip_mode": cfg.get("ip_mode", "dhcp") if role == "cellular" else "dhcp",
                    "mac": item.get("address", ""),
                    "rx_bytes": self._read_sys_stat(name, "rx_bytes"),
                    "tx_bytes": self._read_sys_stat(name, "tx_bytes"),
                }
            )
        return results

    @staticmethod
    def _read_resolv_dns() -> list[str]:
        p = Path("/etc/resolv.conf")
        if not p.exists():
            return []
        servers: list[str] = []
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("nameserver "):
                parts = line.split()
                if len(parts) >= 2:
                    servers.append(parts[1])
        return servers

    def _get_linux_routes_sync(self) -> list[dict[str, Any]]:
        rc, out, _ = _run_cmd(["ip", "-j", "route", "show"])
        if rc != 0 or not out:
            return []
        try:
            data = json.loads(out)
            return [
                {
                    "dst": r.get("dst", ""),
                    "gateway": r.get("gateway", ""),
                    "dev": r.get("dev", ""),
                    "metric": r.get("metric", 0),
                    "protocol": r.get("protocol", ""),
                }
                for r in data
            ]
        except Exception:
            return []

    async def get_routes(self, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        if self.mock:
            eth_metric, cell_metric = self._effective_metrics(cfg)
            overlay = self.board_state_provider(cfg) if callable(self.board_state_provider) else None
            wan_plan = (overlay or {}).get("wan_plan") or {}
            bcfg = (overlay or {}).get("board_config") or {}
            cell_iface = cfg.get("cellular_interface", self.default_interface_for_mode(self._mock_usb_mode))
            eth_iface = cfg.get("eth_interface", "eth0")

            default_routes: list[dict[str, Any]] = []
            # eth0 default route
            eth0_plan = wan_plan.get(eth_iface)
            eth0_enabled = True if eth0_plan is None else bool(eth0_plan["enabled"])
            eth0_cfg = (bcfg.get("interfaces") or {}).get(eth_iface, {})
            eth0_gw = (
                eth0_cfg.get("gateway", "")
                if eth0_cfg.get("mode") == "static"
                else ("192.168.1.1" if eth0_cfg.get("mode", "dhcp_client") == "dhcp_client" else "")
            )
            if self._mock_eth_connected and eth0_enabled and eth0_gw:
                default_routes.append(
                    {
                        "dst": "default",
                        "gateway": eth0_gw,
                        "dev": eth_iface,
                        "metric": int(eth0_plan["metric"]) if eth0_plan else eth_metric,
                        "protocol": "static" if eth0_cfg.get("mode") == "static" else "dhcp",
                    }
                )

            # eth1 default route
            if overlay is not None:
                eth1_plan = wan_plan.get("eth1")
                eth1_cfg = (bcfg.get("interfaces") or {}).get("eth1", {})
                eth1_gw = (
                    eth1_cfg.get("gateway", "")
                    if eth1_cfg.get("mode") == "static"
                    else (overlay.get("eth1_gw", "192.168.50.1") if eth1_cfg.get("mode", "dhcp_client") == "dhcp_client" else "")
                )
                if overlay.get("eth1_connected") and eth1_plan and eth1_plan["enabled"] and eth1_gw:
                    default_routes.append(
                        {
                            "dst": "default",
                            "gateway": eth1_gw,
                            "dev": "eth1",
                            "metric": int(eth1_plan["metric"]),
                            "protocol": "static" if eth1_cfg.get("mode") == "static" else "dhcp",
                        }
                    )

                # wlan0 default route (only when Wi-Fi hardware exists, in client mode, and WAN enabled)
                wifi_cfg = bcfg.get("wifi") or {}
                w_plan = wan_plan.get("wlan0")
                if overlay.get("wifi_available", True) and wifi_cfg.get("mode") == "client" and w_plan and w_plan["enabled"]:
                    default_routes.append(
                        {
                            "dst": "default",
                            "gateway": "192.168.100.1",
                            "dev": "wlan0",
                            "metric": int(w_plan["metric"]),
                            "protocol": "dhcp",
                        }
                    )

            # cellular default route
            cell_plan = wan_plan.get(cell_iface)
            cell_enabled = True if cell_plan is None else bool(cell_plan["enabled"])
            if self._mock_cellular_up and cell_enabled:
                gw = (
                    cfg.get("gateway")
                    if cfg.get("ip_mode") == "static" and cfg.get("gateway")
                    else self._mock_carrier_gw
                )
                default_routes.append(
                    {
                        "dst": "default",
                        "gateway": gw,
                        "dev": cell_iface,
                        "metric": int(cell_plan["metric"]) if cell_plan else cell_metric,
                        "protocol": cfg.get("ip_mode", "dhcp"),
                    }
                )

            default_routes.sort(key=lambda r: int(r["metric"]))

            static_entries: list[dict[str, Any]] = []
            for sr in bcfg.get("static_routes", []):
                static_entries.append(
                    {
                        "dst": sr["destination"],
                        "gateway": sr.get("gateway", ""),
                        "dev": sr["interface"],
                        "metric": int(sr.get("metric", 100)),
                        "protocol": "static",
                    }
                )
            return default_routes + static_entries
        return await asyncio.to_thread(self._get_linux_routes_sync)

    # ── Multi-Mode Cellular Data Connection & Network Apply ───────────────
    async def apply_network_config(
        self,
        cfg: dict[str, Any],
        *,
        profile: dict[str, Any] | None = None,
        usb_mode_hint: str | None = None,
        force_reconnect: bool = False,
    ) -> dict[str, Any]:
        """Apply cellular IPv4 (DHCP/Static), DNS, and failover routing across QMI/MBIM/ECM/RNDIS."""
        self._mock_config = dict(cfg)
        eth_metric, cell_metric = self._effective_metrics(cfg)

        if self.mock:
            self._mock_cellular_up = True
            mode = (usb_mode_hint or self._mock_usb_mode or "ECM").upper()
            return {
                "ok": True,
                "backend": "mock",
                "mode": mode,
                "interface": cfg["cellular_interface"],
                "message": (
                    f"[MOCK] Applied {cfg['ip_mode'].upper()} on {cfg['cellular_interface']} ({mode}) "
                    f"(routing={cfg['routing_mode']}, eth_metric={eth_metric}, cell_metric={cell_metric})"
                ),
            }

        return await asyncio.to_thread(
            self._apply_linux_network_sync,
            cfg,
            eth_metric,
            cell_metric,
            profile,
            usb_mode_hint,
            force_reconnect,
        )

    async def disconnect_cellular(self, usb_mode_hint: str | None = None) -> dict[str, Any]:
        """Cleanly tear down an active QMI/MBIM data session (e.g. before switching USB modes)."""
        if self.mock:
            return {"ok": True, "message": "[MOCK] Disconnected cellular session"}

        def _disc_sync() -> dict[str, Any]:
            det = self.detect_cellular_device(usb_mode_hint=usb_mode_hint)
            if not det:
                return {"ok": True, "message": "No cellular interface present"}
            ctrl = det.get("control_device")
            if det["mode"] == "QMI" and ctrl and shutil.which("qmicli"):
                self._stop_qmi_session_sync(ctrl)
                return {"ok": True, "message": f"Stopped QMI session on {ctrl}"}
            if det["mode"] == "MBIM" and ctrl and shutil.which("mbimcli"):
                _run_cmd(["mbimcli", "-d", ctrl, "--disconnect"], timeout=15)
                return {"ok": True, "message": f"Stopped MBIM session on {ctrl}"}
            return {"ok": True, "message": f"No explicit teardown needed for {det['mode']}"}

        return await asyncio.to_thread(_disc_sync)

    def _find_nm_connection(self, iface: str) -> str | None:
        rc, out, _ = _run_cmd(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show"])
        if rc != 0:
            return None
        for line in out.splitlines():
            parts = line.split(":", 1)
            if len(parts) == 2 and parts[1].strip() == iface:
                return parts[0].strip()
        return None

    def _sync_eth_metric_sync(self, eth_iface: str, eth_metric: int) -> None:
        """Update Ethernet route metric only when it actually differs, avoiding SSH flaps."""
        if not eth_iface or not self.interface_exists(eth_iface):
            return
        routes = self._get_linux_routes_sync()
        for r in routes:
            if r.get("dst") == "default" and r.get("dev") == eth_iface:
                if int(r.get("metric", 0)) == int(eth_metric):
                    return
                break

        if self._backend == "nmcli":
            eth_conn = self._find_nm_connection(eth_iface)
            if eth_conn:
                _run_cmd(["nmcli", "connection", "modify", eth_conn, "ipv4.route-metric", str(eth_metric)])
                _run_cmd(["nmcli", "connection", "up", eth_conn], timeout=15)

    def _run_qmicli(self, ctrl_dev: str, args: list[str], timeout: int = 20) -> tuple[int, str, str]:
        # Run directly on /dev/cdc-wdm* (without -p / qmi-proxy) because qmi-proxy
        # automatically releases WDS Client IDs when the qmicli process exits, which
        # would immediately tear down the cellular data session.
        return _run_cmd(["qmicli", "-d", ctrl_dev, *args], timeout=timeout)

    def _stop_qmi_session_sync(self, ctrl_dev: str) -> None:
        sess = self._qmi_sessions.get(ctrl_dev)
        if sess and sess.get("handle") and sess.get("cid"):
            self._run_qmicli(
                ctrl_dev,
                [f"--wds-stop-network={sess['handle']}", f"--client-cid={sess['cid']}"],
                timeout=15,
            )
            self._qmi_sessions.pop(ctrl_dev, None)
            self._save_qmi_state()

    def _apply_ipv4_route_sync(
        self,
        iface: str,
        ipv4: str,
        prefix: int,
        gateway: str,
        cell_metric: int,
        mtu: int | None = None,
    ) -> tuple[bool, str]:
        if mtu and 576 <= mtu <= 9000:
            _run_cmd(["ip", "link", "set", "dev", iface, "mtu", str(mtu)])
        _run_cmd(["ip", "link", "set", "dev", iface, "up"])
        _run_cmd(["ip", "-4", "addr", "flush", "dev", iface])

        rc_addr, _, err_addr = _run_cmd(["ip", "addr", "replace", f"{ipv4}/{prefix}", "dev", iface])
        if rc_addr != 0:
            return False, f"ip addr replace failed on {iface}: {err_addr}"

        if gateway:
            try:
                net = ipaddress.IPv4Interface(f"{ipv4}/{prefix}").network
                if ipaddress.IPv4Address(gateway) not in net:
                    _run_cmd(["ip", "route", "replace", f"{gateway}/32", "dev", iface])
            except Exception:
                pass
            rc_rt, _, err_rt = _run_cmd(
                ["ip", "route", "replace", "default", "via", gateway, "dev", iface, "metric", str(cell_metric)]
            )
        else:
            rc_rt, _, err_rt = _run_cmd(
                ["ip", "route", "replace", "default", "dev", iface, "metric", str(cell_metric)]
            )
        if rc_rt != 0:
            return False, f"ip route replace failed on {iface}: {err_rt}"
        return True, "OK"

    def _connect_qmi_sync(
        self,
        iface: str,
        ctrl_dev: str,
        cfg: dict[str, Any],
        eth_metric: int,
        cell_metric: int,
        profile: dict[str, Any] | None,
        force_reconnect: bool = False,
    ) -> dict[str, Any]:
        if not shutil.which("qmicli"):
            return {
                "ok": False,
                "backend": "qmicli",
                "mode": "QMI",
                "interface": iface,
                "message": "qmicli is not installed (install libqmi-utils to use QMI mode)",
            }

        # 1. Enable raw_ip framing required by Quectel/SIMCom QMI modems
        raw_ip_path = Path(f"/sys/class/net/{iface}/qmi/raw_ip")
        if raw_ip_path.exists():
            try:
                current_raw = raw_ip_path.read_text(encoding="utf-8").strip().upper()
            except Exception:
                current_raw = ""
            if current_raw != "Y":
                _run_cmd(["ip", "link", "set", "dev", iface, "down"])
                try:
                    raw_ip_path.write_text("Y\n", encoding="utf-8")
                except Exception as exc:
                    return {
                        "ok": False,
                        "backend": "qmicli",
                        "mode": "QMI",
                        "interface": iface,
                        "message": f"Failed to enable raw_ip on {iface}: {exc}",
                    }
        _run_cmd(["ip", "link", "set", "dev", iface, "up"])

        # 2. Check existing packet service status
        rc_st, out_st, _ = self._run_qmicli(ctrl_dev, ["--wds-get-packet-service-status"], timeout=10)
        already_connected = rc_st == 0 and "'connected'" in out_st.lower()

        if force_reconnect and already_connected:
            self._stop_qmi_session_sync(ctrl_dev)
            rc_st, out_st, _ = self._run_qmicli(ctrl_dev, ["--wds-get-packet-service-status"], timeout=10)
            already_connected = rc_st == 0 and "'connected'" in out_st.lower()

        # 3. Start QMI network session if disconnected
        if not already_connected:
            apn = ((profile or {}).get("apn") or "internet").strip()
            pdp_type = ((profile or {}).get("pdp_type") or "IP").upper()
            ip_type = "6" if pdp_type == "IPV6" else "4"
            auth_type = ((profile or {}).get("auth_type") or "NONE").upper()
            username = ((profile or {}).get("username") or "").strip()
            password = (profile or {}).get("password") or ""

            params = [f"apn='{apn}'", f"ip-type={ip_type}"]
            if auth_type in ("PAP", "CHAP") and username:
                params.append(f"auth='{auth_type.lower()}'")
                params.append(f"username='{username}'")
                if password:
                    params.append(f"password='{password}'")

            rc_start, out_start, err_start = self._run_qmicli(
                ctrl_dev,
                [f"--wds-start-network={','.join(params)}", "--client-no-release-cid"],
                timeout=25,
            )
            if rc_start != 0 and "noeffect" not in (out_start + err_start).lower():
                return {
                    "ok": False,
                    "backend": "qmicli",
                    "mode": "QMI",
                    "interface": iface,
                    "message": f"QMI start-network failed on {ctrl_dev}: {err_start or out_start}",
                }
            handle, cid = self.parse_qmi_start_network(out_start)
            if handle and cid:
                self._qmi_sessions[ctrl_dev] = {"handle": handle, "cid": cid, "iface": iface}
                self._save_qmi_state()

        # 4. Query assigned IPv4 / mask / gateway / DNS / MTU from modem
        sess = self._qmi_sessions.get(ctrl_dev)
        if sess and sess.get("cid"):
            rc_cfg, out_cfg, err_cfg = self._run_qmicli(
                ctrl_dev,
                ["--wds-get-current-settings", f"--client-cid={sess['cid']}", "--client-no-release-cid"],
                timeout=15,
            )
            if rc_cfg != 0:
                rc_cfg, out_cfg, err_cfg = self._run_qmicli(ctrl_dev, ["--wds-get-current-settings"], timeout=15)
        else:
            rc_cfg, out_cfg, err_cfg = self._run_qmicli(ctrl_dev, ["--wds-get-current-settings"], timeout=15)
        if rc_cfg != 0:
            return {
                "ok": False,
                "backend": "qmicli",
                "mode": "QMI",
                "interface": iface,
                "message": f"QMI get-current-settings failed on {ctrl_dev}: {err_cfg or out_cfg}",
            }
        qmi_net = self.parse_qmi_current_settings(out_cfg)

        if cfg.get("ip_mode") == "static" and cfg.get("static_ip"):
            ip_addr = cfg["static_ip"]
            prefix = int(cfg.get("prefix_length", 24))
            gateway = cfg.get("gateway") or qmi_net["gateway"]
        else:
            ip_addr = qmi_net["ipv4"]
            prefix = int(qmi_net["prefix_length"])
            gateway = qmi_net["gateway"]

        if not ip_addr:
            return {
                "ok": False,
                "backend": "qmicli",
                "mode": "QMI",
                "interface": iface,
                "message": f"QMI connected on {ctrl_dev}, but no IPv4 address was returned",
            }

        ok_ip, msg_ip = self._apply_ipv4_route_sync(
            iface=iface,
            ipv4=ip_addr,
            prefix=prefix,
            gateway=gateway,
            cell_metric=cell_metric,
            mtu=qmi_net.get("mtu"),
        )
        if not ok_ip:
            return {
                "ok": False,
                "backend": "qmicli",
                "mode": "QMI",
                "interface": iface,
                "message": msg_ip,
            }

        self._apply_cellular_dns_sync(qmi_net.get("dns", []), cfg)
        self._sync_eth_metric_sync(cfg.get("eth_interface", "eth0"), eth_metric)
        return {
            "ok": True,
            "backend": "qmicli",
            "mode": "QMI",
            "interface": iface,
            "ipv4": ip_addr,
            "prefix_length": prefix,
            "gateway": gateway,
            "dns": qmi_net.get("dns", []),
            "message": f"Connected QMI on {iface} ({ip_addr}/{prefix}, gw={gateway or 'none'}, metric={cell_metric})",
        }

    def _connect_mbim_sync(
        self,
        iface: str,
        ctrl_dev: str,
        cfg: dict[str, Any],
        eth_metric: int,
        cell_metric: int,
        profile: dict[str, Any] | None,
        force_reconnect: bool = False,
    ) -> dict[str, Any]:
        if not shutil.which("mbimcli"):
            return {
                "ok": False,
                "backend": "mbimcli",
                "mode": "MBIM",
                "interface": iface,
                "message": "mbimcli is not installed (install libmbim-utils to use MBIM mode)",
            }

        if force_reconnect:
            _run_cmd(["mbimcli", "-d", ctrl_dev, "--disconnect"], timeout=15)

        apn = ((profile or {}).get("apn") or "internet").strip()
        auth_type = ((profile or {}).get("auth_type") or "NONE").upper()
        username = ((profile or {}).get("username") or "").strip()
        password = (profile or {}).get("password") or ""
        parts = [f"apn={apn}", "ip-type=ipv4"]
        if auth_type in ("PAP", "CHAP") and username:
            parts.append(f"auth={auth_type}")
            parts.append(f"username={username}")
            if password:
                parts.append(f"password={password}")

        rc_conn, out_conn, err_conn = _run_cmd(
            ["mbimcli", "-d", ctrl_dev, f"--connect={','.join(parts)}", "--no-close"],
            timeout=25,
        )
        if rc_conn != 0 and "already" not in (out_conn + err_conn).lower():
            return {
                "ok": False,
                "backend": "mbimcli",
                "mode": "MBIM",
                "interface": iface,
                "message": f"MBIM connect failed on {ctrl_dev}: {err_conn or out_conn}",
            }

        rc_ip, out_ip, err_ip = _run_cmd(
            ["mbimcli", "-d", ctrl_dev, "--query-ip-configuration", "--no-open=1", "--no-close"],
            timeout=15,
        )
        if rc_ip != 0:
            rc_ip, out_ip, err_ip = _run_cmd(
                ["mbimcli", "-d", ctrl_dev, "--query-ip-configuration"],
                timeout=15,
            )
        if rc_ip != 0:
            return {
                "ok": False,
                "backend": "mbimcli",
                "mode": "MBIM",
                "interface": iface,
                "message": f"MBIM query-ip-configuration failed: {err_ip or out_ip}",
            }

        mbim_net = self.parse_mbim_ip_config(out_ip)
        if cfg.get("ip_mode") == "static" and cfg.get("static_ip"):
            ip_addr = cfg["static_ip"]
            prefix = int(cfg.get("prefix_length", 24))
            gateway = cfg.get("gateway") or mbim_net["gateway"]
        else:
            ip_addr = mbim_net["ipv4"]
            prefix = int(mbim_net["prefix_length"])
            gateway = mbim_net["gateway"]

        if not ip_addr:
            return {
                "ok": False,
                "backend": "mbimcli",
                "mode": "MBIM",
                "interface": iface,
                "message": f"MBIM connected on {ctrl_dev}, but no IPv4 address was returned",
            }

        ok_ip, msg_ip = self._apply_ipv4_route_sync(
            iface=iface,
            ipv4=ip_addr,
            prefix=prefix,
            gateway=gateway,
            cell_metric=cell_metric,
            mtu=mbim_net.get("mtu"),
        )
        if not ok_ip:
            return {
                "ok": False,
                "backend": "mbimcli",
                "mode": "MBIM",
                "interface": iface,
                "message": msg_ip,
            }

        self._apply_cellular_dns_sync(mbim_net.get("dns", []), cfg)
        self._sync_eth_metric_sync(cfg.get("eth_interface", "eth0"), eth_metric)
        return {
            "ok": True,
            "backend": "mbimcli",
            "mode": "MBIM",
            "interface": iface,
            "ipv4": ip_addr,
            "prefix_length": prefix,
            "gateway": gateway,
            "dns": mbim_net.get("dns", []),
            "message": f"Connected MBIM on {iface} ({ip_addr}/{prefix}, gw={gateway or 'none'}, metric={cell_metric})",
        }

    @staticmethod
    def _apply_cellular_dns_sync(
        carrier_dns: list[str],
        cfg: dict[str, Any],
        resolv_path: Path | None = None,
    ) -> list[str]:
        """Ensure QMI/MBIM carrier or configured DNS servers are present in /etc/resolv.conf."""
        target = resolv_path or Path("/etc/resolv.conf")
        desired: list[str] = []
        for candidate in (
            *(carrier_dns or []),
            str(cfg.get("dns_primary") or "").strip(),
            str(cfg.get("dns_secondary") or "").strip(),
        ):
            if not candidate or candidate in desired:
                continue
            try:
                ipaddress.ip_address(candidate)
                desired.append(candidate)
            except ValueError:
                continue
        if not desired:
            desired = ["8.8.8.8", "1.1.1.1"]

        try:
            existing_text = target.read_text(encoding="utf-8", errors="ignore") if target.exists() else ""
            existing_ns: set[str] = set()
            for line in existing_text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    existing_ns.add(parts[1])

            missing = [ns for ns in desired if ns not in existing_ns]
            if not missing:
                return desired

            prefix = "" if (not existing_text or existing_text.endswith("\n")) else "\n"
            addition = "".join(f"nameserver {ns}\n" for ns in missing)
            target.write_text(existing_text + prefix + addition, encoding="utf-8")
        except Exception:
            pass
        return desired

    def _apply_linux_network_sync(
        self,
        cfg: dict[str, Any],
        eth_metric: int,
        cell_metric: int,
        profile: dict[str, Any] | None = None,
        usb_mode_hint: str | None = None,
        force_reconnect: bool = False,
    ) -> dict[str, Any]:
        eth_iface = cfg.get("eth_interface", "eth0")
        dns_servers = [d for d in (cfg.get("dns_primary"), cfg.get("dns_secondary")) if d]

        detected = self.detect_cellular_device(
            preferred_iface=cfg.get("cellular_interface"),
            usb_mode_hint=usb_mode_hint,
        )
        cell_iface = cfg.get("cellular_interface", "usb0")
        mode = (usb_mode_hint or "ECM").upper()
        ctrl_dev: str | None = None

        if detected:
            # Always use the real detected device if configured interface doesn't exist
            if not self.interface_exists(cell_iface) or detected["interface"] == cell_iface:
                cell_iface = detected["interface"]
                mode = detected["mode"]
                ctrl_dev = detected.get("control_device")

        if not self.interface_exists(cell_iface):
            return {
                "ok": False,
                "backend": self._backend,
                "mode": mode,
                "interface": cell_iface,
                "message": f"Cellular interface '{cell_iface}' not found on host",
            }

        # Dispatch QMI / MBIM directly to their native WWAN managers
        if mode == "QMI" and ctrl_dev:
            return self._connect_qmi_sync(
                iface=cell_iface,
                ctrl_dev=ctrl_dev,
                cfg=cfg,
                eth_metric=eth_metric,
                cell_metric=cell_metric,
                profile=profile,
                force_reconnect=force_reconnect,
            )

        if mode == "MBIM" and ctrl_dev:
            return self._connect_mbim_sync(
                iface=cell_iface,
                ctrl_dev=ctrl_dev,
                cfg=cfg,
                eth_metric=eth_metric,
                cell_metric=cell_metric,
                profile=profile,
                force_reconnect=force_reconnect,
            )

        # ECM / RNDIS Ethernet-style cellular interface via NetworkManager (nmcli) or iproute2
        if self._backend == "nmcli":
            conn = self._find_nm_connection(cell_iface)
            if not conn:
                conn = f"iriv-cellular-{cell_iface}"
                _run_cmd(["nmcli", "connection", "add", "type", "ethernet", "ifname", cell_iface, "con-name", conn])

            cmd = ["nmcli", "connection", "modify", conn, "ipv4.route-metric", str(cell_metric)]
            if cfg["ip_mode"] == "static" and cfg.get("static_ip"):
                cidr = f"{cfg['static_ip']}/{cfg.get('prefix_length', 24)}"
                cmd.extend(["ipv4.method", "manual", "ipv4.addresses", cidr])
                if cfg.get("gateway"):
                    cmd.extend(["ipv4.gateway", cfg["gateway"]])
                if dns_servers:
                    cmd.extend(["ipv4.dns", " ".join(dns_servers), "ipv4.ignore-auto-dns", "yes"])
            else:
                cmd.extend(["ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", ""])
                if dns_servers:
                    cmd.extend(["ipv4.dns", " ".join(dns_servers), "ipv4.ignore-auto-dns", "no"])
                else:
                    cmd.extend(["ipv4.dns", "", "ipv4.ignore-auto-dns", "no"])

            rc, _, err = _run_cmd(cmd)
            if rc != 0:
                return {"ok": False, "backend": "nmcli", "mode": mode, "interface": cell_iface, "message": f"nmcli modify failed: {err}"}

            if force_reconnect:
                _run_cmd(["nmcli", "connection", "down", conn], timeout=10)
            rc_up, _, err_up = _run_cmd(["nmcli", "connection", "up", conn], timeout=15)
            if rc_up != 0:
                return {"ok": False, "backend": "nmcli", "mode": mode, "interface": cell_iface, "message": f"nmcli up failed: {err_up}"}

            self._sync_eth_metric_sync(eth_iface, eth_metric)
            return {
                "ok": True,
                "backend": "nmcli",
                "mode": mode,
                "interface": cell_iface,
                "message": f"Applied {cfg['ip_mode'].upper()} on {cell_iface} ({mode}) and updated route metrics via NetworkManager",
            }

        # Fallback using iproute2
        _run_cmd(["ip", "link", "set", cell_iface, "up"])
        if cfg["ip_mode"] == "static" and cfg.get("static_ip"):
            _run_cmd(["ip", "addr", "flush", "dev", cell_iface])
            rc, _, err = _run_cmd(["ip", "addr", "add", f"{cfg['static_ip']}/{cfg.get('prefix_length', 24)}", "dev", cell_iface])
            if rc != 0:
                return {"ok": False, "backend": "ip", "mode": mode, "interface": cell_iface, "message": f"ip addr add failed: {err}"}
            if cfg.get("gateway"):
                _run_cmd(
                    [
                        "ip",
                        "route",
                        "replace",
                        "default",
                        "via",
                        cfg["gateway"],
                        "dev",
                        cell_iface,
                        "metric",
                        str(cell_metric),
                    ]
                )
        else:
            if shutil.which("dhclient"):
                _run_cmd(["dhclient", "-r", cell_iface], timeout=10)
                _run_cmd(["dhclient", cell_iface], timeout=15)

        return {
            "ok": True,
            "backend": "ip",
            "mode": mode,
            "interface": cell_iface,
            "message": f"Applied {cfg['ip_mode'].upper()} on {cell_iface} ({mode}) via iproute2",
        }

    async def bounce_interface(
        self,
        iface: str,
        *,
        cfg: dict[str, Any] | None = None,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Bring cellular Linux interface down and back up (Watchdog Level 1 recovery, mode-aware)."""
        if self.mock:
            self._mock_cellular_up = False
            await asyncio.sleep(0.15)
            self._mock_cellular_up = True
            return {"ok": True, "message": f"[MOCK] Bounced interface {iface}"}

        def _bounce_sync() -> dict[str, Any]:
            det = self.detect_cellular_device(preferred_iface=iface)
            if det and det["mode"] in ("QMI", "MBIM") and det.get("control_device"):
                eff_cfg = dict(cfg or self._mock_config)
                eff_cfg["cellular_interface"] = det["interface"]
                eth_metric, cell_metric = self._effective_metrics(eff_cfg)
                return self._apply_linux_network_sync(
                    eff_cfg,
                    eth_metric,
                    cell_metric,
                    profile=profile,
                    usb_mode_hint=det["mode"],
                    force_reconnect=True,
                )

            if self._backend == "nmcli":
                conn = self._find_nm_connection(iface)
                if conn:
                    _run_cmd(["nmcli", "connection", "down", conn], timeout=10)
                    rc, _, err = _run_cmd(["nmcli", "connection", "up", conn], timeout=15)
                    return {"ok": rc == 0, "message": f"Bounced {conn}" if rc == 0 else err}
            _run_cmd(["ip", "link", "set", iface, "down"])
            time.sleep(1.0)
            rc, _, err = _run_cmd(["ip", "link", "set", iface, "up"])
            return {"ok": rc == 0, "message": f"Bounced {iface}" if rc == 0 else err}

        return await asyncio.to_thread(_bounce_sync)

    async def ping_check(
        self,
        target: str,
        count: int = 1,
        timeout: int = 4,
        interface: str | None = None,
    ) -> dict[str, Any]:
        """Run ICMP ping test (optionally bound to cellular interface)."""
        if self.mock:
            await asyncio.sleep(0.05)
            if self._mock_outage or not self._mock_cellular_up:
                return {
                    "ok": False,
                    "target": target,
                    "interface": interface or self._mock_config.get("cellular_interface", "usb0"),
                    "transmitted": count,
                    "received": 0,
                    "loss_percent": 100.0,
                    "avg_ms": None,
                    "output": (
                        f"PING {target} via {interface or 'usb0'}: 56 data bytes\n"
                        f"--- {target} ping statistics ---\n"
                        f"{count} packets transmitted, 0 received, 100% packet loss"
                    ),
                }
            avg = 34.6
            lines = [f"PING {target} ({target}) via {interface or 'usb0'}: 56(84) bytes of data."]
            for i in range(1, count + 1):
                lines.append(f"64 bytes from {target}: icmp_seq={i} ttl=115 time={avg + (i - 1) * 1.4:.1f} ms")
            lines.append(f"--- {target} ping statistics ---")
            lines.append(f"{count} packets transmitted, {count} received, 0% packet loss")
            lines.append(f"rtt min/avg/max/mdev = 33.8/{avg:.1f}/38.2/1.5 ms")
            return {
                "ok": True,
                "target": target,
                "interface": interface or self._mock_config.get("cellular_interface", "usb0"),
                "transmitted": count,
                "received": count,
                "loss_percent": 0.0,
                "avg_ms": avg,
                "output": "\n".join(lines),
            }

        def _ping_sync() -> dict[str, Any]:
            cmd = ["ping", "-c", str(count), "-W", str(timeout)]
            if interface:
                cmd.extend(["-I", interface])
            cmd.append(target)
            rc, out, err = _run_cmd(cmd, timeout=max(5, count * timeout + 3))
            combined = "\n".join(p for p in (out, err) if p)
            avg_ms = None
            m_rtt = re.search(r"=\s*[\d.]+/([\d.]+)/", combined)
            if m_rtt:
                avg_ms = float(m_rtt.group(1))
            loss = 0.0 if rc == 0 else 100.0
            m_loss = re.search(r"(\d+(?:\.\d+)?)%\s*packet loss", combined)
            if m_loss:
                loss = float(m_loss.group(1))
            received = count
            m_rx = re.search(r"(\d+)\s+received", combined)
            if m_rx:
                received = int(m_rx.group(1))
            return {
                "ok": rc == 0 and received > 0,
                "target": target,
                "interface": interface,
                "transmitted": count,
                "received": received,
                "loss_percent": loss,
                "avg_ms": avg_ms,
                "output": combined,
            }

        return await asyncio.to_thread(_ping_sync)

    async def dns_lookup(self, hostname: str) -> dict[str, Any]:
        """Resolve a hostname to IPv4/IPv6 addresses."""
        start = time.monotonic()
        if self.mock and (self._mock_outage or not self._mock_cellular_up):
            return {
                "ok": False,
                "hostname": hostname,
                "addresses": [],
                "duration_ms": int((time.monotonic() - start) * 1000),
                "error": "Temporary failure in name resolution (simulated outage)",
            }

        def _resolve_sync() -> dict[str, Any]:
            try:
                infos = socket.getaddrinfo(hostname, None)
                addrs = sorted({info[4][0] for info in infos})
                return {
                    "ok": len(addrs) > 0,
                    "hostname": hostname,
                    "addresses": addrs,
                    "duration_ms": int((time.monotonic() - start) * 1000),
                    "error": None,
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "hostname": hostname,
                    "addresses": [],
                    "duration_ms": int((time.monotonic() - start) * 1000),
                    "error": str(exc),
                }

        return await asyncio.to_thread(_resolve_sync)
