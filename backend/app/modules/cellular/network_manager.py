"""Linux network interface, Static IP, DNS, traffic counters, and failover routing manager."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any


def _run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


class NetworkManagerAdapter:
    """Manages Raspberry Pi OS network interfaces (nmcli primary, ip/dhcpcd fallback) and mock mode."""

    def __init__(self, mock: bool = False) -> None:
        self.mock = mock
        self._backend: str = "mock" if mock else ("nmcli" if shutil.which("nmcli") else "ip")
        # Mock state
        self._mock_started = time.monotonic()
        self._mock_rx_bytes = 12_450_320
        self._mock_tx_bytes = 4_820_110
        self._mock_eth_connected = True
        self._mock_cellular_up = True
        self._mock_outage = False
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

    def set_mock_state(
        self,
        *,
        carrier_ip: str | None = None,
        cellular_up: bool | None = None,
        outage: bool | None = None,
        eth_connected: bool | None = None,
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

    def sync_config(self, cfg: dict[str, Any]) -> None:
        self._mock_config = dict(cfg)

    def _effective_metrics(self, cfg: dict[str, Any]) -> tuple[int, int]:
        mode = cfg.get("routing_mode", "eth_primary")
        if mode == "eth_primary":
            return 100, 400
        if mode == "cellular_primary":
            return 400, 100
        return int(cfg.get("eth_metric", 100)), int(cfg.get("cellular_metric", 400))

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
        cell_iface = cfg.get("cellular_interface", "usb0")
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
        return [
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
                "state": "UP" if self._mock_eth_connected else "DOWN",
                "ipv4": "192.168.1.50" if self._mock_eth_connected else "",
                "prefix_length": 24,
                "gateway": "192.168.1.1" if self._mock_eth_connected else "",
                "dns": ["192.168.1.1", "8.8.8.8"] if self._mock_eth_connected else [],
                "metric": eth_metric,
                "ip_mode": "dhcp",
                "mac": "d8:3a:dd:4c:10:88",
                "rx_bytes": 84_120_000,
                "tx_bytes": 19_450_000,
            },
        ]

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

            role = "other"
            if name == cell_name or name.startswith(("usb", "wwan", "ppp")):
                role = "cellular"
            elif name == eth_name or name.startswith(("eth", "en")):
                role = "ethernet"
            elif name.startswith("wlan"):
                role = "wifi"

            route = route_by_dev.get(name, {})
            results.append(
                {
                    "name": name,
                    "role": role,
                    "state": item.get("operstate", "UNKNOWN"),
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
            routes: list[dict[str, Any]] = []
            if self._mock_eth_connected:
                routes.append(
                    {
                        "dst": "default",
                        "gateway": "192.168.1.1",
                        "dev": cfg.get("eth_interface", "eth0"),
                        "metric": eth_metric,
                        "protocol": "dhcp",
                    }
                )
            if self._mock_cellular_up:
                gw = (
                    cfg.get("gateway")
                    if cfg.get("ip_mode") == "static" and cfg.get("gateway")
                    else self._mock_carrier_gw
                )
                routes.append(
                    {
                        "dst": "default",
                        "gateway": gw,
                        "dev": cfg.get("cellular_interface", "usb0"),
                        "metric": cell_metric,
                        "protocol": cfg.get("ip_mode", "dhcp"),
                    }
                )
            routes.sort(key=lambda r: int(r["metric"]))
            return routes
        return await asyncio.to_thread(self._get_linux_routes_sync)

    async def apply_network_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Apply cellular IPv4 (DHCP/Static), DNS, and failover routing metrics."""
        self._mock_config = dict(cfg)
        eth_metric, cell_metric = self._effective_metrics(cfg)

        if self.mock:
            self._mock_cellular_up = True
            return {
                "ok": True,
                "backend": "mock",
                "message": (
                    f"[MOCK] Applied {cfg['ip_mode'].upper()} on {cfg['cellular_interface']} "
                    f"(routing={cfg['routing_mode']}, eth_metric={eth_metric}, cell_metric={cell_metric})"
                ),
            }

        return await asyncio.to_thread(self._apply_linux_network_sync, cfg, eth_metric, cell_metric)

    def _find_nm_connection(self, iface: str) -> str | None:
        rc, out, _ = _run_cmd(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show"])
        if rc != 0:
            return None
        for line in out.splitlines():
            parts = line.split(":", 1)
            if len(parts) == 2 and parts[1].strip() == iface:
                return parts[0].strip()
        return None

    def _apply_linux_network_sync(
        self,
        cfg: dict[str, Any],
        eth_metric: int,
        cell_metric: int,
    ) -> dict[str, Any]:
        cell_iface = cfg["cellular_interface"]
        eth_iface = cfg.get("eth_interface", "eth0")
        dns_servers = [d for d in (cfg.get("dns_primary"), cfg.get("dns_secondary")) if d]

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
                return {"ok": False, "backend": "nmcli", "message": f"nmcli modify failed: {err}"}

            rc_up, _, err_up = _run_cmd(["nmcli", "connection", "up", conn], timeout=15)
            if rc_up != 0:
                return {"ok": False, "backend": "nmcli", "message": f"nmcli up failed: {err_up}"}

            # Update Ethernet metric if Ethernet connection exists
            eth_conn = self._find_nm_connection(eth_iface)
            if eth_conn:
                _run_cmd(["nmcli", "connection", "modify", eth_conn, "ipv4.route-metric", str(eth_metric)])
                _run_cmd(["nmcli", "connection", "up", eth_conn], timeout=15)

            return {
                "ok": True,
                "backend": "nmcli",
                "message": f"Applied {cfg['ip_mode'].upper()} on {cell_iface} and updated route metrics via NetworkManager",
            }

        # Fallback using iproute2
        _run_cmd(["ip", "link", "set", cell_iface, "up"])
        if cfg["ip_mode"] == "static" and cfg.get("static_ip"):
            _run_cmd(["ip", "addr", "flush", "dev", cell_iface])
            rc, _, err = _run_cmd(["ip", "addr", "add", f"{cfg['static_ip']}/{cfg.get('prefix_length', 24)}", "dev", cell_iface])
            if rc != 0:
                return {"ok": False, "backend": "ip", "message": f"ip addr add failed: {err}"}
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
            "message": f"Applied {cfg['ip_mode'].upper()} on {cell_iface} via iproute2",
        }

    async def bounce_interface(self, iface: str) -> dict[str, Any]:
        """Bring cellular Linux interface down and back up (Watchdog Level 1 recovery)."""
        if self.mock:
            self._mock_cellular_up = False
            await asyncio.sleep(0.15)
            self._mock_cellular_up = True
            return {"ok": True, "message": f"[MOCK] Bounced interface {iface}"}

        def _bounce_sync() -> dict[str, Any]:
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
