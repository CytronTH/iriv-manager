"""Tests for Remote Support (Cloudflare Tunnel + Temporary Support Auth + Web Terminal)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def test_remote_quick_tunnel_lifecycle_and_overview(authed_client: TestClient) -> None:
    # Initially stopped
    st = authed_client.get("/api/remote/status")
    assert st.status_code == 200
    data = st.json()
    assert data["state"] == "stopped"
    assert data["cloudflared_installed"] is True

    # Start quick tunnel with temporary support passcode
    started = authed_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True},
    )
    assert started.status_code == 200
    sdata = started.json()
    assert sdata["state"] == "running"
    assert sdata["mode"] == "quick"
    assert sdata["public_url"].startswith("https://")
    assert sdata["public_url"].endswith(".trycloudflare.com")
    assert sdata["support_access_enabled"] is True
    assert sdata["support_passcode"].startswith("IRIV-")
    assert sdata["remaining_seconds"] > 1700

    # Overview reflects running remote module
    ov = authed_client.get("/api/system/overview").json()
    remote_mod = next(m for m in ov["modules"] if m["id"] == "remote")
    assert remote_mod["status"] == "RUNNING"
    assert remote_mod["summary"]["public_url"] == sdata["public_url"]

    # Extend by 30 minutes
    ext = authed_client.post("/api/remote/tunnel/extend", json={"extra_minutes": 30})
    assert ext.status_code == 200
    assert ext.json()["remaining_seconds"] > 3400

    # Stop tunnel
    stopped = authed_client.post("/api/remote/tunnel/stop")
    assert stopped.status_code == 200
    assert stopped.json()["state"] == "stopped"
    assert stopped.json()["public_url"] == ""
    assert stopped.json()["support_passcode"] == ""


def test_temporary_support_passcode_auth_and_revocation(app_client: TestClient) -> None:
    # Support login must fail when no tunnel is active
    bad = app_client.post("/api/auth/login", json={"username": "support", "password": "IRIV-AAAA-BBBB"})
    assert bad.status_code == 401

    # Admin logs in and starts tunnel
    assert app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code == 200
    started = app_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "quick", "duration_minutes": 60, "enable_support_passcode": True},
    ).json()
    passcode = started["support_passcode"]

    # Separate client (distinct cookie jar) for Support technician without re-running app lifespan
    support_client = TestClient(app_client.app)
    login_resp = support_client.post(
        "/api/auth/login",
        json={"username": "support", "password": passcode},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["role"] == "support"

    # Support can read overview & remote status (passcode hidden for support role)
    assert support_client.get("/api/system/overview").status_code == 200
    rs = support_client.get("/api/remote/status")
    assert rs.status_code == 200
    assert rs.json()["state"] == "running"
    assert rs.json()["support_passcode"] == ""

    # Support cannot change admin password or modify named tunnel config
    cp = support_client.post(
        "/api/auth/change-password",
        json={"current_password": passcode, "new_password": "newpassword123"},
    )
    assert cp.status_code == 403
    cfg_resp = support_client.put("/api/remote/config", json={"named_hostname_hint": "https://evil.test"})
    assert cfg_resp.status_code == 403

    # Admin stops the tunnel -> support session is immediately revoked!
    assert app_client.post("/api/remote/tunnel/stop").status_code == 200
    revoked = support_client.get("/api/auth/me")
    assert revoked.status_code == 401


def test_named_tunnel_config_and_start(authed_client: TestClient) -> None:
    # Starting named tunnel without token should fail cleanly
    fail = authed_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "named", "duration_minutes": 0, "enable_support_passcode": False},
    )
    assert fail.status_code == 400

    # Save token & hostname hint
    save = authed_client.put(
        "/api/remote/config",
        json={
            "named_tunnel_token": "eyJhIjoiZGVtby10b2tlbiJ9",
            "named_hostname_hint": "https://iriv-lab.example.com",
        },
    )
    assert save.status_code == 200
    st = authed_client.get("/api/remote/status").json()
    assert st["has_named_token"] is True
    assert st["named_hostname_hint"] == "https://iriv-lab.example.com"

    # Start named tunnel
    started = authed_client.post(
        "/api/remote/tunnel/start",
        json={"mode": "named", "duration_minutes": 0, "enable_support_passcode": False},
    )
    assert started.status_code == 200
    assert started.json()["state"] == "running"
    assert started.json()["public_url"] == "https://iriv-lab.example.com"

    # Stop & clear token
    assert authed_client.post("/api/remote/tunnel/stop").status_code == 200
    assert authed_client.delete("/api/remote/config/token").status_code == 200
    assert authed_client.get("/api/remote/status").json()["has_named_token"] is False


def test_web_terminal_websocket_auth_and_shell(app_client: TestClient) -> None:
    # Unauthenticated websocket must be rejected
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with app_client.websocket_connect("/api/remote/terminal/ws") as ws:
            ws.receive_json()
    assert exc_info.value.code == 4401

    # Authenticate and connect to Web Terminal
    assert app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code == 200
    with app_client.websocket_connect("/api/remote/terminal/ws") as ws:
        status_msg = ws.receive_json()
        assert status_msg["type"] == "status"
        assert status_msg["mode"] == "mock"

        banner_msg = ws.receive_json()
        assert banner_msg["type"] == "output"
        assert "IRIV Manager Web Terminal" in banner_msg["data"]

        # Ping/pong keepalive
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}

        # Run a command
        ws.send_json({"type": "input", "data": "uname -a\r"})
        out_msg = ws.receive_json()
        assert out_msg["type"] == "output"
        assert "Linux iriv-picontrol" in out_msg["data"]

        # Exit shell cleanly
        ws.send_json({"type": "input", "data": "exit\r"})
        bye = ws.receive_json()
        assert bye["type"] == "output"
        exit_msg = ws.receive_json()
        assert exit_msg["type"] == "exit"
