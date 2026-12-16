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

    cellular_mod = next(m for m in overview["modules"] if m["id"] == "cellular")
    assert cellular_mod["name"] == "Cellular Manager"
    assert cellular_mod["enabled"] is True
    assert cellular_mod["status"] == "CONNECTED"
    assert cellular_mod["summary"]["cellular_ip"] != ""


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

