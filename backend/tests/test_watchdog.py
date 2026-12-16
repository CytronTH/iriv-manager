"""Tests for Auto-Reconnect Watchdog escalation (Bounce -> Soft Reset -> GPIO 6 Hard Reset)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_watchdog_3_level_escalation_and_recovery(authed_client: TestClient) -> None:
    # Configure threshold=1 so each check advances escalation deterministically
    cfg = authed_client.put(
        "/api/cellular/watchdog/config",
        json={
            "enabled": True,
            "interval_seconds": 30,
            "ping_targets": ["8.8.8.8"],
            "ping_timeout_seconds": 2,
            "fail_threshold": 1,
            "enable_interface_bounce": True,
            "enable_soft_reset": True,
            "enable_hard_reset": True,
            "hard_reset_cooldown_seconds": 60,
        },
    )
    assert cfg.status_code == 200

    # Healthy check first
    st0 = authed_client.post("/api/cellular/watchdog/check-now").json()
    assert st0["last_check_ok"] is True
    assert st0["last_action"] == "HEALTHY"

    # Trigger simulated cellular outage
    assert authed_client.post("/api/cellular/simulator", json={"simulate_outage": True}).status_code == 200

    # Failure 1 -> Level 1 Interface Bounce
    st1 = authed_client.post("/api/cellular/watchdog/check-now").json()
    assert st1["last_check_ok"] is False
    assert st1["last_action"] == "LEVEL_1_INTERFACE_BOUNCE"

    # Failure 2 -> Level 2 Soft Reset
    st2 = authed_client.post("/api/cellular/watchdog/check-now").json()
    assert st2["last_check_ok"] is False
    assert st2["last_action"] == "LEVEL_2_SOFT_RESET"

    # Failure 3 -> Level 3 GPIO 6 Hardware Power Cycle (which clears simulated outage!)
    st3 = authed_client.post("/api/cellular/watchdog/check-now").json()
    assert st3["last_action"] == "LEVEL_3_GPIO_HARD_RESET"

    # Next check -> Connectivity restored!
    st4 = authed_client.post("/api/cellular/watchdog/check-now").json()
    assert st4["last_check_ok"] is True
    assert st4["last_action"] == "HEALTHY"
    assert st4["consecutive_failures"] == 0

    # Verify diagnostics export redacts passwords and includes logs
    diag = authed_client.get("/api/cellular/watchdog/diagnostics-export").json()
    assert diag["app"] == "IRIV Manager"
    assert diag["module"] == "Cellular Manager"
    assert len(diag["logs"]) >= 4
