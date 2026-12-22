"""Automated tests for v1.2 System Identity, Timezone/NTP, and Hardware RTC (PCF85063)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _login_support(client: TestClient) -> TestClient:
    start = client.post("/api/remote/tunnel/start", json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True})
    assert start.status_code == 200
    passcode = start.json()["support_passcode"]
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"username": "support", "password": passcode})
    assert login.status_code == 200
    assert login.json()["role"] == "support"
    return client


def test_time_identity_hostname_and_rtc_sync(authed_client: TestClient) -> None:
    res = authed_client.get("/api/system/time-identity")
    assert res.status_code == 200
    data = res.json()
    assert data["hostname"].startswith("iriv-")
    assert data["timezone"] == "Asia/Bangkok"
    assert data["rtc"]["present"] is True
    assert data["rtc"]["drift_seconds"] != 0.0

    tz_res = authed_client.get("/api/system/timezones")
    assert tz_res.status_code == 200
    assert "Asia/Bangkok" in tz_res.json()["timezones"]

    # Invalid RFC-1123 hostname rejected
    bad_host = authed_client.put("/api/system/hostname", json={"hostname": "-bad host!"})
    assert bad_host.status_code == 422

    # Valid hostname update reflected in overview
    ok_host = authed_client.put("/api/system/hostname", json={"hostname": "iriv-line-a01"})
    assert ok_host.status_code == 200
    assert ok_host.json()["ok"] is True
    assert ok_host.json()["data"]["hostname"] == "iriv-line-a01"

    ov = authed_client.get("/api/system/overview")
    assert ov.json()["system"]["hostname"] == "iriv-line-a01"

    # Timezone / NTP update
    t_res = authed_client.put(
        "/api/system/time",
        json={"timezone": "Asia/Singapore", "ntp_enabled": False, "manual_time_iso": None},
    )
    assert t_res.status_code == 200
    assert t_res.json()["data"]["timezone"] == "Asia/Singapore"
    assert t_res.json()["data"]["ntp_enabled"] is False

    # RTC sync clears mock drift
    rtc_res = authed_client.post("/api/system/rtc/sync", json={"direction": "system_to_rtc"})
    assert rtc_res.status_code == 200
    assert rtc_res.json()["data"]["rtc"]["drift_seconds"] == 0.0


def test_support_role_blocked_from_modifying_hostname_time_rtc(authed_client: TestClient) -> None:
    support_client = _login_support(authed_client)
    assert support_client.get("/api/system/time-identity").status_code == 200
    assert support_client.put("/api/system/hostname", json={"hostname": "hacked-box"}).status_code == 403
    assert support_client.put("/api/system/time", json={"timezone": "UTC", "ntp_enabled": True}).status_code == 403
    assert support_client.post("/api/system/rtc/sync", json={"direction": "system_to_rtc"}).status_code == 403
