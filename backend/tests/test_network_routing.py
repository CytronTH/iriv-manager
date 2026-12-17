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


def test_gpio_chip_cm5_gpiochip0_does_not_shadow_rp1(monkeypatch) -> None:
    import subprocess
    from pathlib import Path
    from app.modules.cellular import gpio_power

    monkeypatch.setattr(gpio_power.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "gpiodetect" else None)

    def fake_exists(self: Path) -> bool:
        return str(self).replace("\\", "/") in ("/dev/gpiochip0", "/dev/gpiochip4")

    monkeypatch.setattr(Path, "exists", fake_exists)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0],
            0,
            stdout=(
                "gpiochip0 [gpio-brcmstb@107d508500] (32 lines)\n"
                "gpiochip4 [pinctrl-rp1] (54 lines)\n"
            ),
            stderr="",
        ),
    )
    assert gpio_power.detect_gpio_chip("gpiochip0", pin=6) == "gpiochip4"
    assert gpio_power.detect_gpio_chip("auto", pin=6) == "gpiochip4"


def test_gpio_power_libgpiod_v2_error_not_masked(monkeypatch) -> None:
    import subprocess
    import pytest
    from app.modules.cellular import gpio_power

    monkeypatch.setattr(gpio_power.shutil, "which", lambda name: "/usr/bin/gpioset" if name == "gpioset" else None)

    def fake_run(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="gpioset (libgpiod) v2.1.3\n", stderr="")
        if "-c" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="gpioset: unable to request lines: Device or resource busy")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="gpioset: invalid option -- 'x'")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ctrl = gpio_power.GpioPowerController(chip="gpiochip0", pin=6, mock=False)
    with pytest.raises(RuntimeError, match="Device or resource busy"):
        ctrl._set_gpio_sync("gpiochip0", 0)


def test_edgeai_eth1_cdc_ncm_non_modem_vid_guard(tmp_path, monkeypatch) -> None:
    """Verify EdgeAI USB3 GbE NIC (eth1 with cdc_ncm / ASIX 0b95) is NOT hijacked as cellular, while Quectel 2c7c IS."""
    import app.modules.cellular.network_manager as nm_mod

    # 1. Verify _read_netdev_usb_vid walks up parent directories (up to 4 levels) for idVendor
    fake_net = tmp_path / "sys_net_vid_walk"
    (fake_net / "usb0" / "device").mkdir(parents=True)
    (fake_net / "usb0" / "idVendor").write_text("2C7C\n", encoding="utf-8")
    monkeypatch.setattr(nm_mod, "SYS_CLASS_NET", fake_net)
    assert nm_mod._read_netdev_usb_vid("usb0") == "2c7c"
    assert nm_mod._read_netdev_usb_vid("nonexistent0") == ""

    # 2. Simulate EdgeAI CM5 sysfs with eth0 (macb) + eth1 (USB3 GbE ASIX cdc_ncm, VID 0b95)
    sys_net = tmp_path / "sys_class_net"
    (sys_net / "eth0" / "device").mkdir(parents=True)
    (sys_net / "eth1" / "device").mkdir(parents=True)

    monkeypatch.setattr(nm_mod, "SYS_CLASS_NET", sys_net)
    driver_map = {"eth0": "macb", "eth1": "cdc_ncm"}
    vid_map = {"eth0": "", "eth1": "0b95"}
    monkeypatch.setattr(nm_mod.NetworkManagerAdapter, "_read_netdev_driver", staticmethod(lambda name: driver_map.get(name, "")))
    monkeypatch.setattr(nm_mod, "_read_netdev_usb_vid", lambda name: vid_map.get(name, ""))

    nm = nm_mod.NetworkManagerAdapter(mock=False)
    assert nm.detect_cellular_device() is None
    assert nm._classify_interface_role("eth1", cell_name="usb0", detected_cell_name="", eth_name="eth0") == "ethernet"
    # Even if cellular_interface were misconfigured to eth1, non-modem VID eth1 MUST stay ethernet
    assert nm._classify_interface_role("eth1", cell_name="eth1", detected_cell_name="", eth_name="eth0") == "ethernet"

    # 3. Now add a real Quectel EC25 USB modem on usb0 (cdc_ether, idVendor=2c7c)
    (sys_net / "usb0" / "device").mkdir(parents=True)
    driver_map["usb0"] = "cdc_ether"
    vid_map["usb0"] = "2c7c"

    det = nm.detect_cellular_device()
    assert det is not None
    assert det["interface"] == "usb0"
    assert det["mode"] == "ECM"
    assert nm._classify_interface_role("usb0", cell_name="usb0", detected_cell_name="usb0", eth_name="eth0") == "cellular"
    assert nm._classify_interface_role("eth1", cell_name="usb0", detected_cell_name="usb0", eth_name="eth0") == "ethernet"


def test_network_backend_requires_running_networkmanager(monkeypatch) -> None:
    import app.modules.cellular.network_manager as nm_mod

    monkeypatch.setattr(nm_mod.shutil, "which", lambda name: "/usr/bin/nmcli" if name == "nmcli" else None)

    # Bullseye with nmcli binary present but dhcpcd active -> NetworkManager not running -> 'ip'
    monkeypatch.setattr(nm_mod, "_run_cmd", lambda cmd, timeout=10: (1, "not running", "Error: NetworkManager is not running"))
    assert nm_mod.NetworkManagerAdapter._detect_backend(mock=False) == "ip"

    # Bookworm/Trixie with NetworkManager running -> 'nmcli'
    monkeypatch.setattr(nm_mod, "_run_cmd", lambda cmd, timeout=10: (0, "running", ""))
    assert nm_mod.NetworkManagerAdapter._detect_backend(mock=False) == "nmcli"


def test_apply_cellular_dns_populates_empty_resolv_conf(tmp_path) -> None:
    """QMI/MBIM connections must populate /etc/resolv.conf without duplicating existing nameservers."""
    from app.modules.cellular.network_manager import NetworkManagerAdapter

    resolv = tmp_path / "resolv.conf"
    resolv.write_text("# Generated by NetworkManager\n", encoding="utf-8")

    applied = NetworkManagerAdapter._apply_cellular_dns_sync(
        carrier_dns=["203.144.207.29", "invalid-ip"],
        cfg={"dns_primary": "8.8.8.8", "dns_secondary": "1.1.1.1"},
        resolv_path=resolv,
    )
    assert applied == ["203.144.207.29", "8.8.8.8", "1.1.1.1"]
    text = resolv.read_text(encoding="utf-8")
    assert "nameserver 203.144.207.29" in text
    assert "nameserver 8.8.8.8" in text
    assert "nameserver 1.1.1.1" in text

    # Re-applying should not duplicate lines
    NetworkManagerAdapter._apply_cellular_dns_sync(
        carrier_dns=["203.144.207.29"],
        cfg={"dns_primary": "8.8.8.8"},
        resolv_path=resolv,
    )
    assert resolv.read_text(encoding="utf-8").count("nameserver 8.8.8.8") == 1

