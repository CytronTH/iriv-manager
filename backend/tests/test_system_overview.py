"""Tests for IRIV Manager System Overview and Hardware Settings endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_system_overview(authed_client: TestClient) -> None:
    health = authed_client.get("/api/health").json()
    assert health["app"] == "IRIV Manager"
    assert health["status"] == "ok"

    overview = authed_client.get("/api/system/overview").json()
    assert overview["app"] == "IRIV Manager"
    assert overview["mode"] == "mock"
    assert "IRIV PiControl" in overview["system"]["board_model"]
    assert overview["system"]["cpu_cores"] >= 1
    assert overview["system"]["memory_total_mb"] > 0
    assert overview["system"]["disk_total_gb"] > 0
    assert overview["system"]["serial_number"] != ""
    assert overview["system"]["ai_hat"]["detected"] is True
    assert "Hailo" in overview["system"]["ai_hat"]["model"]
    assert overview["nodered_service"]["installed"] is True

    cellular_mod = next(m for m in overview["modules"] if m["id"] == "cellular")
    assert cellular_mod["name"] == "Cellular Manager"
    assert cellular_mod["enabled"] is True
    assert cellular_mod["status"] == "CONNECTED"
    assert cellular_mod["summary"]["cellular_ip"] != ""


def test_power_control_permissions_and_oled_feedback(authed_client: TestClient) -> None:
    # Admin can reboot
    r_reb = authed_client.post("/api/system/power/reboot")
    assert r_reb.status_code == 200
    assert r_reb.json()["ok"] is True
    assert r_reb.json()["data"]["action"] == "reboot"

    # Admin can shutdown
    r_sd = authed_client.post("/api/system/power/shutdown")
    assert r_sd.status_code == 200
    assert r_sd.json()["ok"] is True
    assert r_sd.json()["data"]["action"] == "shutdown"

    # Start a temporary support session to verify role permissions
    t_start = authed_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True},
    )
    assert t_start.status_code == 200
    passcode = t_start.json()["support_passcode"]
    assert passcode

    # Login as support using a separate cookie jar (without re-entering app lifespan)
    support_client = TestClient(authed_client.app)
    login = support_client.post("/api/auth/login", json={"username": "support", "password": passcode})
    assert login.status_code == 200
    assert login.json()["role"] == "support"

    # Support CAN reboot
    sup_reb = support_client.post("/api/system/power/reboot")
    assert sup_reb.status_code == 200
    assert sup_reb.json()["ok"] is True

    # Support CANNOT shutdown (403 Forbidden)
    sup_sd = support_client.post("/api/system/power/shutdown")
    assert sup_sd.status_code == 403

    # Support CANNOT disable/enable Node-RED (403 Forbidden)
    assert support_client.post("/api/system/nodered/disable").status_code == 403
    assert support_client.post("/api/system/nodered/enable").status_code == 403


def test_nodered_service_disable_and_enable_syncs_conflicts(authed_client: TestClient) -> None:
    st0 = authed_client.get("/api/system/nodered").json()
    assert st0["installed"] is True
    assert st0["active"] is True
    assert st0["enabled"] is True

    # Disable Node-RED service -> Wi-Fi hotspot conflict clears automatically
    res_dis = authed_client.post("/api/system/nodered/disable")
    assert res_dis.status_code == 200
    assert res_dis.json()["ok"] is True
    assert res_dis.json()["data"]["status"]["active"] is False
    assert res_dis.json()["data"]["status"]["enabled"] is False

    st1 = authed_client.get("/api/system/nodered").json()
    assert st1["active"] is False
    assert st1["wifi_conflict"] is False
    assert st1["oled_conflict"] is False

    net_after = authed_client.get("/api/cellular/network").json()
    assert net_after["nodered_hotspot"]["nodered_service_active"] is False
    assert net_after["nodered_hotspot"]["active_conflict"] is False

    # Re-enable Node-RED service
    res_en = authed_client.post("/api/system/nodered/enable")
    assert res_en.status_code == 200
    assert res_en.json()["ok"] is True
    assert res_en.json()["data"]["status"]["active"] is True
    assert res_en.json()["data"]["status"]["enabled"] is True


def test_physical_button_shutdown_hold_simulation(authed_client: TestClient) -> None:
    # Verify default button config has 5s shutdown hold enabled
    st = authed_client.get("/api/oled/status").json()
    assert st["config"]["button"]["shutdown_hold_enabled"] is True
    assert st["config"]["button"]["shutdown_hold_ms"] == 5000

    # Simulate 5s hold -> triggers shutdown action in mock mode and clears OLED
    sim = authed_client.post(
        "/api/oled/control",
        json={"action": "simulate_button", "press_type": "shutdown_hold"},
    )
    assert sim.status_code == 200
    assert sim.json()["ok"] is True
    container = authed_client.app.state.container
    assert container.system.last_power_action is not None
    assert container.system.last_power_action["action"] == "shutdown"
    assert container.system.last_power_action["source"] == "user_button"


def test_offline_modem_fast_fails_immediately(tmp_path) -> None:
    import time
    from fastapi.testclient import TestClient
    from app.config import AppConfig
    from app.main import create_app

    cfg = AppConfig(
        mode="hardware",
        db_path=tmp_path / "offline_test.db",
        static_dir=tmp_path / "static",
        serial_port="/dev/ttyUSB_NONEXISTENT_99",
    )
    app = create_app(config=cfg, start_watchdog=False)
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code == 200
        start = time.monotonic()
        resp = client.get("/api/system/overview")
        elapsed = time.monotonic() - start
        assert resp.status_code == 200
        assert elapsed < 1.5
        data = resp.json()
        assert data["modules"][0]["status"] == "MODEM_OFFLINE"

