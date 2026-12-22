"""Automated tests for v1.2 Systemd Service Manager, Live Logs, and Docker Manager."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_systemd_units_pinning_control_and_protection(authed_client: TestClient) -> None:
    res = authed_client.get("/api/services/units")
    assert res.status_code == 200
    units = {u["unit"]: u for u in res.json()["units"]}
    assert "iriv-manager.service" in units
    assert units["iriv-manager.service"]["protected"] is True

    # Stopping protected iriv-manager.service is blocked
    stop_self = authed_client.post("/api/services/units/iriv-manager.service/stop")
    assert stop_self.status_code == 400

    # Controlling non-protected unit works
    stop_mqtt = authed_client.post("/api/services/units/mosquitto.service/stop")
    assert stop_mqtt.status_code == 200
    assert stop_mqtt.json()["data"]["unit"]["active_state"] == "inactive"

    start_mqtt = authed_client.post("/api/services/units/mosquitto.service/start")
    assert start_mqtt.status_code == 200
    assert start_mqtt.json()["data"]["unit"]["active_state"] == "active"

    # Pin & unpin custom unit
    pin = authed_client.post("/api/services/units/pin", json={"unit": "my-plc-bridge"})
    assert pin.status_code == 200
    assert "my-plc-bridge.service" in pin.json()["data"]["pinned_units"]

    unpin = authed_client.delete("/api/services/units/pin/my-plc-bridge.service")
    assert unpin.status_code == 200
    assert "my-plc-bridge.service" not in unpin.json()["data"]["pinned_units"]


def test_journalctl_logs_filter_and_download(authed_client: TestClient) -> None:
    logs = authed_client.get("/api/services/logs?unit=iriv-manager.service&priority=all")
    assert logs.status_code == 200
    assert logs.json()["count"] > 0
    assert all(e["unit"] == "iriv-manager.service" for e in logs.json()["entries"])

    dl = authed_client.get("/api/services/logs/download?unit=all")
    assert dl.status_code == 200
    assert "attachment;" in dl.headers.get("content-disposition", "")
    assert "iriv-manager.service" in dl.text


def test_docker_overview_control_logs_and_support_readonly(authed_client: TestClient) -> None:
    dk = authed_client.get("/api/services/docker")
    assert dk.status_code == 200
    body = dk.json()
    assert body["available"] is True
    assert len(body["containers"]) >= 2

    cid = body["containers"][0]["id"]
    stop = authed_client.post(f"/api/services/docker/{cid}/stop")
    assert stop.status_code == 200
    assert stop.json()["data"]["container"]["state"] == "exited"

    restart = authed_client.post(f"/api/services/docker/{cid}/restart")
    assert restart.status_code == 200
    assert restart.json()["data"]["container"]["state"] == "running"

    clogs = authed_client.get(f"/api/services/docker/{cid}/logs")
    assert clogs.status_code == 200
    assert clogs.json()["ok"] is True
    assert len(clogs.json()["logs"]) > 0

    # Support role can view services/logs/docker, but CANNOT start/stop/restart!
    start = authed_client.post("/api/remote/tunnel/start", json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True})
    assert start.status_code == 200
    code = start.json()["support_passcode"]
    authed_client.post("/api/auth/logout")
    authed_client.post("/api/auth/login", json={"username": "support", "password": code})

    assert authed_client.get("/api/services/units").status_code == 200
    assert authed_client.get("/api/services/logs").status_code == 200
    assert authed_client.get("/api/services/docker").status_code == 200
    assert authed_client.post("/api/services/units/mosquitto.service/restart").status_code == 403
    assert authed_client.post(f"/api/services/docker/{cid}/restart").status_code == 403
