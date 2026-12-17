"""Comprehensive tests for Multi-WAN Priority, Static Routes, Ethernet DHCP Router,
NAT/Policy Routing, Wi-Fi 3-Mode Manager, and Node-RED Hotspot Takeover.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import Database
from app.modules.cellular.board_network_service import BoardNetworkService
from app.modules.cellular.network_manager import NetworkManagerAdapter


def test_multi_wan_priority_and_static_routes(authed_client: TestClient) -> None:
    # 1. Switch wlan0 to client mode so all 4 interfaces can act as WAN uplinks
    w_resp = authed_client.put(
        "/api/cellular/network/wifi",
        json={
            "interface": "wlan0",
            "mode": "client",
            "client_ssid": "Factory-Office-5G",
            "client_password": "secretpassword",
        },
    )
    assert w_resp.status_code == 200
    assert w_resp.json()["ok"] is True

    # 2. Reorder WAN priority: wlan0 (#1) -> cellular (#2) -> eth0 (#3) -> eth1 (#4 disabled)
    p_resp = authed_client.put(
        "/api/cellular/network/wan-priority",
        json={
            "use_custom_metrics": False,
            "wan_priority": [
                {"interface": "wlan0", "enabled": True, "custom_metric": 100},
                {"interface": "cellular", "enabled": True, "custom_metric": 200},
                {"interface": "eth0", "enabled": True, "custom_metric": 300},
                {"interface": "eth1", "enabled": False, "custom_metric": 400},
            ],
        },
    )
    assert p_resp.status_code == 200
    assert p_resp.json()["ok"] is True

    net = authed_client.get("/api/cellular/network").json()
    default_routes = [r for r in net["routes"] if r["dst"] == "default"]
    assert [r["dev"] for r in default_routes] == ["wlan0", "usb0", "eth0"]
    assert [r["metric"] for r in default_routes] == [100, 200, 300]

    # 3. Add a custom static route for an OT/PLC subnet
    sr_resp = authed_client.post(
        "/api/cellular/network/static-routes",
        json={
            "destination": "10.99.50.0/24",
            "gateway": "192.168.50.254",
            "interface": "eth1",
            "metric": 120,
            "comment": "Plant B PLC Subnet",
        },
    )
    assert sr_resp.status_code == 200
    route_id = sr_resp.json()["data"]["route"]["id"]

    net2 = authed_client.get("/api/cellular/network").json()
    assert any(
        r["dst"] == "10.99.50.0/24" and r["dev"] == "eth1" and r["gateway"] == "192.168.50.254"
        for r in net2["routes"]
    )

    # 4. Delete the static route
    del_resp = authed_client.delete(f"/api/cellular/network/static-routes/{route_id}")
    assert del_resp.status_code == 200
    net3 = authed_client.get("/api/cellular/network").json()
    assert not any(r["dst"] == "10.99.50.0/24" for r in net3["routes"])


def test_ethernet_router_dhcp_reservations_and_validation(authed_client: TestClient) -> None:
    # Configure eth1 as DHCP Server / Router pinned to eth0 with a PLC static reservation
    resp = authed_client.put(
        "/api/cellular/network/interfaces/eth1",
        json={
            "mode": "router",
            "static_ip": "",
            "prefix_length": 24,
            "gateway": "",
            "dns_servers": ["8.8.8.8", "1.1.1.1"],
            "dhcp": {
                "gateway_ip": "192.168.30.1",
                "prefix_length": 24,
                "range_start": "192.168.30.100",
                "range_end": "192.168.30.200",
                "lease_time": "12h",
                "dns_servers": ["8.8.8.8", "1.1.1.1"],
                "internet_mode": "pin_wan",
                "pinned_wan": "eth0",
                "reservations": [
                    {
                        "mac": "00:1b:1b:04:22:11",
                        "ip": "192.168.30.50",
                        "hostname": "PLC-Main",
                    }
                ],
            },
        },
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    net = authed_client.get("/api/cellular/network").json()
    eth1 = next(i for i in net["interfaces"] if i["name"] == "eth1")
    assert eth1["ipv4"] == "192.168.30.1"
    assert eth1["ip_mode"] == "router"
    # Router port should be excluded from WAN default routes
    assert not any(r["dst"] == "default" and r["dev"] == "eth1" for r in net["routes"])

    # Active leases endpoint returns simulated clients + static reservation status
    leases_resp = authed_client.get("/api/cellular/network/dhcp-leases?interface=eth1").json()
    eth1_leases = leases_resp["leases"]["eth1"]
    assert any(l["mac"] == "00:1b:1b:04:22:11" and l["is_static"] is True for l in eth1_leases)

    # Reject invalid DHCP range (outside subnet)
    bad_range = authed_client.put(
        "/api/cellular/network/interfaces/eth1",
        json={
            "mode": "router",
            "dhcp": {
                "gateway_ip": "192.168.30.1",
                "prefix_length": 24,
                "range_start": "192.168.99.100",
                "range_end": "192.168.99.200",
                "lease_time": "12h",
                "dns_servers": ["8.8.8.8"],
                "internet_mode": "isolated",
                "pinned_wan": "",
                "reservations": [],
            },
        },
    )
    assert bad_range.status_code == 422

    # Reject pin_wan without specifying pinned_wan
    bad_pin = authed_client.put(
        "/api/cellular/network/interfaces/eth1",
        json={
            "mode": "router",
            "dhcp": {
                "gateway_ip": "192.168.30.1",
                "prefix_length": 24,
                "range_start": "192.168.30.100",
                "range_end": "192.168.30.200",
                "lease_time": "12h",
                "dns_servers": ["8.8.8.8"],
                "internet_mode": "pin_wan",
                "pinned_wan": "",
                "reservations": [],
            },
        },
    )
    assert bad_pin.status_code == 422


def test_wifi_modes_scan_and_mock_nodered_takeover(authed_client: TestClient) -> None:
    # 1. Mock Node-RED hotspot conflict initially detected
    net = authed_client.get("/api/cellular/network").json()
    assert net["nodered_hotspot"]["detected"] is True
    assert net["nodered_hotspot"]["active_conflict"] is True

    # 2. Take over from Node-RED
    tk = authed_client.post("/api/cellular/network/wifi/takeover-nodered")
    assert tk.status_code == 200
    assert tk.json()["ok"] is True

    net2 = authed_client.get("/api/cellular/network").json()
    assert net2["nodered_hotspot"]["active_conflict"] is False
    assert net2["nodered_hotspot"]["taken_over"] is True

    # 3. Scan Wi-Fi networks
    scan = authed_client.get("/api/cellular/network/wifi/scan").json()
    assert len(scan["networks"]) >= 2

    # 4. Disable Wi-Fi completely
    off = authed_client.put(
        "/api/cellular/network/wifi",
        json={"interface": "wlan0", "mode": "disabled"},
    )
    assert off.status_code == 200
    net3 = authed_client.get("/api/cellular/network").json()
    wlan = next(i for i in net3["interfaces"] if i["name"] == "wlan0")
    assert wlan["state"] == "DOWN"

    # 5. Restore Node-RED backup
    rst = authed_client.post("/api/cellular/network/wifi/restore-nodered")
    assert rst.status_code == 200
    assert rst.json()["ok"] is True


def test_dnsmasq_config_nat_firewall_and_policy_routing_builders(tmp_path: Path) -> None:
    db = Database(tmp_path / "net_unit.db")
    db.init_schema()
    nm = NetworkManagerAdapter(mock=True)
    svc = BoardNetworkService(db=db, network=nm, mode="mock")

    # 1. Test dnsmasq config rendering (isolated vs auto_wan + static reservation)
    dhcp_cfg = {
        "gateway_ip": "192.168.20.1",
        "prefix_length": 24,
        "range_start": "192.168.20.100",
        "range_end": "192.168.20.200",
        "lease_time": "12h",
        "dns_servers": ["8.8.8.8", "1.1.1.1"],
        "internet_mode": "pin_wan",
        "pinned_wan": "eth0",
        "reservations": [
            {"mac": "00:1b:1b:04:22:11", "ip": "192.168.20.50", "hostname": "PLC-1"}
        ],
    }
    conf = svc.render_dnsmasq_config(
        "eth1",
        dhcp_cfg,
        tmp_path / "eth1.leases",
        tmp_path / "eth1.pid",
    )
    assert "port=0" in conf
    assert "interface=eth1" in conf
    assert "bind-interfaces" in conf
    assert "dhcp-range=192.168.20.100,192.168.20.200,255.255.255.0,12h" in conf
    assert "dhcp-option=option:dns-server,8.8.8.8,1.1.1.1" in conf
    assert "dhcp-host=00:1b:1b:04:22:11,192.168.20.50,PLC-1" in conf

    # 2. Test dnsmasq lease file parsing
    leases = svc.parse_dnsmasq_leases(
        "1735689600 00:1b:1b:04:22:11 192.168.20.50 PLC-1 *\n"
        "1735689700 aa:bb:cc:dd:ee:ff 192.168.20.105 * *\n",
        "eth1",
        reservations=dhcp_cfg["reservations"],
    )
    assert len(leases) == 2
    assert leases[0]["is_static"] is True
    assert leases[0]["hostname"] == "PLC-1"
    assert leases[1]["is_static"] is False
    assert leases[1]["hostname"] == ""

    # 3. Test NAT & Pin-WAN Policy Routing command generation
    bcfg = svc.get_config()
    bcfg["interfaces"]["eth1"]["mode"] = "router"
    bcfg["interfaces"]["eth1"]["dhcp"] = dhcp_cfg
    bcfg["wifi"]["mode"] = "ap"
    bcfg["wifi"]["ap_dhcp"]["internet_mode"] = "isolated"

    fake_routes = [
        {"dst": "default", "gateway": "100.84.215.1", "dev": "usb0", "metric": 100},
        {"dst": "default", "gateway": "192.168.1.1", "dev": "eth0", "metric": 200},
    ]
    fw = svc.build_nat_firewall_commands(bcfg, fake_routes)
    assert fw["needs_ip_forward"] is True
    # eth1 pinned to eth0 -> MASQUERADE only to eth0 + policy routing table pointing to eth0 gw
    assert ["iptables", "-t", "nat", "-A", "IRIV_POSTROUTING", "-s", "192.168.20.0/24", "-o", "eth0", "-j", "MASQUERADE"] in fw["iptables_cmds"]
    assert ["iptables", "-A", "IRIV_FORWARD", "-i", "eth1", "-o", "eth0", "-j", "ACCEPT"] in fw["iptables_cmds"]
    assert ["iptables", "-A", "IRIV_FORWARD", "-i", "eth1", "-j", "DROP"] in fw["iptables_cmds"]
    # wlan0 isolated -> dropped on IRIV_FORWARD
    assert ["iptables", "-A", "IRIV_FORWARD", "-i", "wlan0", "-j", "DROP"] in fw["iptables_cmds"]
    # Policy rule routes eth1 subnet via eth0 gateway even though usb0 has lower metric
    assert len(fw["policy_rules"]) == 1
    assert fw["policy_rules"][0]["pinned_if"] == "eth0"
    assert fw["policy_rules"][0]["pinned_gw"] == "192.168.1.1"
    assert fw["policy_rules"][0]["subnet"] == "192.168.20.0/24"
    db.close()


def test_real_nodered_flows_file_takeover_and_restore(tmp_path: Path, monkeypatch) -> None:
    """Test real filesystem Node-RED flows.json inspection, backup, disable, and restore."""
    import app.modules.cellular.board_network_service as bns_mod

    monkeypatch.setattr(bns_mod, "_run_cmd", lambda cmd, timeout=15: (0, "active", ""))

    flows_file = tmp_path / "flows.json"
    sample_flows = [
        {"id": "tab-misc", "type": "tab", "label": "MISC"},
        {
            "id": "node-hotspot",
            "type": "exec",
            "z": "tab-misc",
            "name": "IRIV AP Hotspot",
            "command": "sudo nmcli device wifi hotspot ssid iriv password iriv1234",
            "addpay": "",
        },
        {
            "id": "node-plc",
            "type": "modbus-read",
            "z": "tab-misc",
            "name": "Read PLC Registers",
        },
    ]
    flows_file.write_text(json.dumps(sample_flows, indent=2), encoding="utf-8")

    db = Database(tmp_path / "nr_unit.db")
    db.init_schema()
    nm = NetworkManagerAdapter(mock=False)
    svc = BoardNetworkService(
        db=db,
        network=nm,
        mode="hardware",
        nodered_search_globs=[str(tmp_path / "flows*.json")],
    )

    # 1. Detect active conflict
    info = svc.inspect_nodered_hotspot()
    assert info["detected"] is True
    assert info["active_conflict"] is True
    assert info["matched_nodes"][0]["id"] == "node-hotspot"
    assert info["matched_nodes"][0]["tab_name"] == "MISC"

    # 2. Take over safely (backup created, only hotspot node gets d=True, PLC node untouched)
    res = svc._takeover_nodered_sync(svc.get_config())
    assert res["ok"] is True
    backup_path = Path(res["details"]["backup_path"])
    assert backup_path.is_file()

    updated = json.loads(flows_file.read_text(encoding="utf-8"))
    hotspot_node = next(n for n in updated if n["id"] == "node-hotspot")
    plc_node = next(n for n in updated if n["id"] == "node-plc")
    assert hotspot_node.get("d") is True
    assert "d" not in plc_node

    info2 = svc.inspect_nodered_hotspot()
    assert info2["active_conflict"] is False
    assert info2["taken_over"] is True

    # 3. Restore backup cleanly
    rst = svc._restore_nodered_sync(svc.get_config())
    assert rst["ok"] is True
    restored = json.loads(flows_file.read_text(encoding="utf-8"))
    hotspot_restored = next(n for n in restored if n["id"] == "node-hotspot")
    assert hotspot_restored.get("d") is not True
    db.close()


def test_non_wifi_board_graceful_handling(authed_client: TestClient) -> None:
    """Simulate a CM4/CM5 Lite board without Wi-Fi hardware and verify clean non-WiFi behavior."""
    container = authed_client.app.state.container
    bn = container.board_network

    # Default mock board has Wi-Fi available
    net_wifi = authed_client.get("/api/cellular/network").json()
    assert net_wifi["wifi_available"] is True
    assert any(i["name"] == "wlan0" for i in net_wifi["interfaces"])

    # Switch to non-WiFi board
    bn._mock_wifi_available = False
    try:
        net = authed_client.get("/api/cellular/network").json()
        assert net["wifi_available"] is False
        assert not any(i["name"] == "wlan0" for i in net["interfaces"])
        assert net["wan_plan"]["wlan0"]["enabled"] is False
        assert net["wan_plan"]["wlan0"]["blocked_reason"] == "hardware_absent"

        # Trying to apply Wi-Fi config must fail cleanly WITHOUT mutating saved DB config
        before_wifi_cfg = bn.get_config()["wifi"]
        upd = authed_client.put(
            "/api/cellular/network/wifi",
            json={"interface": "wlan0", "mode": "client", "client_ssid": "GhostNet", "client_password": "secret"},
        )
        assert upd.status_code == 200
        assert upd.json()["ok"] is False
        assert "No Wi-Fi hardware" in upd.json()["message"]
        assert bn.get_config()["wifi"] == before_wifi_cfg

        # Wi-Fi scan returns empty list
        scan = authed_client.get("/api/cellular/network/wifi/scan").json()
        assert scan["networks"] == []

        # DHCP leases omit wlan0
        leases = authed_client.get("/api/cellular/network/dhcp-leases").json()["leases"]
        assert "wlan0" not in leases

        # NAT/Firewall builder omits wlan0 router rules
        fw = bn.build_nat_firewall_commands(bn.get_config(), [])
        assert not any("wlan0" in cmd for cmd in fw["iptables_cmds"])
    finally:
        bn._mock_wifi_available = True
