"""Tests for SIM PIN management and Fixed IP / Private APN profile application."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_thai_presets_seeded_and_fixed_ip_profile_apply(authed_client: TestClient) -> None:
    profiles = authed_client.get("/api/cellular/profiles").json()
    names = [p["name"] for p in profiles]
    assert "AIS Internet" in names
    assert "TrueMove H Internet" in names
    assert "dtac Internet" in names

    # Create a custom Private APN / Fixed IP profile with PAP auth and Static PDP IP
    create_resp = authed_client.post(
        "/api/cellular/profiles",
        json={
            "name": "Factory AIS Fixed IP",
            "carrier": "AIS Private",
            "apn": "fixedip.factory.ais",
            "pdp_type": "IP",
            "auth_type": "PAP",
            "username": "iriv_plant01",
            "password": "secret_password",
            "static_pdp_ip": "10.220.45.10",
            "network_mode": "LTE",
            "roaming_enabled": False,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["static_pdp_ip"] == "10.220.45.10"

    # Apply the Fixed IP profile
    apply_resp = authed_client.post(f"/api/cellular/profiles/{created['id']}/apply")
    assert apply_resp.status_code == 200
    applied = apply_resp.json()
    assert applied["ok"] is True
    assert applied["assigned_ip"] == "10.220.45.10"
    assert any("AT+CGDCONT=1" in (s["command"] or "") and "10.220.45.10" in (s["command"] or "") for s in applied["steps"])

    # Verify via AT console that modem stored the exact APN + Static PDP IP
    at_resp = authed_client.post("/api/cellular/console/at", json={"command": "AT+CGDCONT?"}).json()
    assert at_resp["ok"] is True
    assert "fixedip.factory.ais" in at_resp["raw"]
    assert "10.220.45.10" in at_resp["raw"]


def test_sim_pin_lock_and_unlock_flow(authed_client: TestClient) -> None:
    # Simulate SIM PIN locked via simulator endpoint
    sim_upd = authed_client.post("/api/cellular/simulator", json={"sim_state": "SIM PIN"})
    assert sim_upd.status_code == 200

    status_before = authed_client.get("/api/cellular/status").json()
    assert status_before["connection_state"] == "SIM_LOCKED"
    assert status_before["sim"]["state"] == "SIM PIN"

    # Wrong PIN fails
    bad_pin = authed_client.post("/api/cellular/sim/unlock", json={"pin": "9999"})
    assert bad_pin.status_code == 400

    # Correct PIN (1234) unlocks SIM
    good_pin = authed_client.post("/api/cellular/sim/unlock", json={"pin": "1234"})
    assert good_pin.status_code == 200

    status_after = authed_client.get("/api/cellular/status").json()
    assert status_after["sim"]["state"] == "READY"
    assert status_after["connection_state"] == "CONNECTED"
