"""Tests for Linux Static IP, USB Network Mode switching, and Failover Routing."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_static_ip_and_failover_routing(authed_client: TestClient) -> None:
    # Configure static IPv4 + Cellular Primary routing
    upd = authed_client.put(
        "/api/cellular/network/config",
        json={
            "cellular_interface": "usb0",
            "ip_mode": "static",
            "static_ip": "10.55.12.20",
            "prefix_length": 24,
            "gateway": "10.55.12.1",
            "dns_primary": "8.8.8.8",
            "dns_secondary": "1.1.1.1",
            "routing_mode": "cellular_primary",
            "eth_interface": "eth0",
            "eth_metric": 400,
            "cellular_metric": 100,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["ok"] is True

    net = authed_client.get("/api/cellular/network").json()
    cell_iface = next(i for i in net["interfaces"] if i["name"] == "usb0")
    assert cell_iface["ipv4"] == "10.55.12.20"
    assert cell_iface["gateway"] == "10.55.12.1"
    assert cell_iface["metric"] == 100
    # First default route should now be usb0 (cellular primary)
    assert net["routes"][0]["dev"] == "usb0"


def test_usb_network_mode_switch(authed_client: TestClient) -> None:
    resp = authed_client.post("/api/cellular/network/usb-mode", json={"mode": "QMI", "reboot_now": True})
    assert resp.status_code == 200
    assert resp.json()["data"]["rebooted"] is True
    assert resp.json()["data"]["expected_interface"] == "wwan0"

    net = authed_client.get("/api/cellular/network").json()
    assert net["usb_mode"] == "QMI"
    assert net["config"]["cellular_interface"] == "wwan0"
    assert any(i["name"] == "wwan0" and i["role"] == "cellular" for i in net["interfaces"])

    # Switching back to ECM should sync cellular_interface back to usb0
    resp2 = authed_client.post("/api/cellular/network/usb-mode", json={"mode": "ECM", "reboot_now": True})
    assert resp2.status_code == 200
    assert resp2.json()["data"]["expected_interface"] == "usb0"
    net2 = authed_client.get("/api/cellular/network").json()
    assert net2["usb_mode"] == "ECM"
    assert net2["config"]["cellular_interface"] == "usb0"


def test_qmi_and_mbim_parsers() -> None:
    from app.modules.cellular.network_manager import NetworkManagerAdapter

    start_out = """
    [/dev/cdc-wdm0] Network started
            Packet data handle: '2270658480'
    [/dev/cdc-wdm0] Client ID not released:
            Service: 'wds'
                CID: '18'
    """
    handle, cid = NetworkManagerAdapter.parse_qmi_start_network(start_out)
    assert handle == "2270658480"
    assert cid == "18"

    settings_out = """
    [/dev/cdc-wdm0] Current settings retrieved:
               IP Family: IPv4
            IPv4 address: 10.123.45.67
        IPv4 subnet mask: 255.255.255.252
    IPv4 gateway address: 10.123.45.68
        IPv4 primary DNS: 115.178.58.10
      IPv4 secondary DNS: 115.178.58.26
                     MTU: 1500
    """
    qmi_cfg = NetworkManagerAdapter.parse_qmi_current_settings(settings_out)
    assert qmi_cfg["ipv4"] == "10.123.45.67"
    assert qmi_cfg["prefix_length"] == 30
    assert qmi_cfg["gateway"] == "10.123.45.68"
    assert qmi_cfg["dns"] == ["115.178.58.10", "115.178.58.26"]
    assert qmi_cfg["mtu"] == 1500

    mbim_out = """
    IPv4 configuration available: 'address, gateway, dns, mtu'
         IP [0]: '100.64.12.5/30'
        Gateway: '100.64.12.6'
        DNS [0]: '8.8.8.8'
        DNS [1]: '1.1.1.1'
            MTU: '1460'
    """
    mbim_cfg = NetworkManagerAdapter.parse_mbim_ip_config(mbim_out)
    assert mbim_cfg["ipv4"] == "100.64.12.5"
    assert mbim_cfg["prefix_length"] == 30
    assert mbim_cfg["gateway"] == "100.64.12.6"
    assert mbim_cfg["dns"] == ["8.8.8.8", "1.1.1.1"]
    assert mbim_cfg["mtu"] == 1460


def test_gpio_chip_autodetect_cm5(monkeypatch) -> None:
    import subprocess
    from pathlib import Path
    from app.modules.cellular import gpio_power

    monkeypatch.setattr(gpio_power.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "gpiodetect" else None)

    def fake_exists(self: Path) -> bool:
        return str(self).replace("\\", "/") == "/dev/gpiochip15"

    monkeypatch.setattr(Path, "exists", fake_exists)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0],
            0,
            stdout=(
                "gpiochip11 [gpio-brcmstb@107d517c00] (15 lines)\n"
                "gpiochip15 [pinctrl-rp1] (54 lines)\n"
            ),
            stderr="",
        ),
    )
    assert gpio_power.detect_gpio_chip("gpiochip0", pin=6) == "gpiochip15"
