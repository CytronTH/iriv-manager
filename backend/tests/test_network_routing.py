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

    net = authed_client.get("/api/cellular/network").json()
    assert net["usb_mode"] == "QMI"
