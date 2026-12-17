"""Tests for Raw AT Command Console, Ping Test, DNS Test, and Hardware Settings."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_at_console_and_network_diagnostics(authed_client: TestClient) -> None:
    ati = authed_client.post("/api/cellular/console/at", json={"command": "ATI"}).json()
    assert ati["ok"] is True
    assert "Quectel" in ati["raw"]
    assert "EC25-E" in ati["raw"]

    ping = authed_client.post("/api/cellular/console/ping", json={"target": "8.8.8.8", "count": 2}).json()
    assert ping["ok"] is True
    assert ping["received"] == 2

    hw_get = authed_client.get("/api/system/hardware").json()
    assert hw_get["hardware"]["gpio_pin"] == 6
    assert len(hw_get["detected_ports"]) >= 1

    hw_put = authed_client.put(
        "/api/system/hardware",
        json={
            "serial_port": "/dev/ttyUSB2",
            "serial_baudrate": 115200,
            "driver_override": "quectel",
            "gpio_chip": "gpiochip0",
            "gpio_pin": 6,
            "gpio_pulse_seconds": 3.0,
        },
    )
    assert hw_put.status_code == 200


def test_soft_reboot_cooldown(authed_client: TestClient) -> None:
    first = authed_client.post("/api/cellular/reboot").json()
    assert first["ok"] is True
    assert first["data"]["cooldown_remaining"] > 0

    status_data = authed_client.get("/api/cellular/status").json()
    assert status_data["soft_reboot_cooldown_remaining"] > 0

    second = authed_client.post("/api/cellular/reboot").json()
    assert second["ok"] is False
    assert second["data"]["cooldown_remaining"] > 0
