"""Tests for authentication, password changes, and login rate limiting."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_unauthenticated_blocked(app_client: TestClient) -> None:
    assert app_client.get("/api/system/overview").status_code == 401
    assert app_client.get("/api/cellular/status").status_code == 401


def test_login_logout_and_change_password(app_client: TestClient) -> None:
    resp = app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "admin"
    assert body["must_change_password"] is True
    assert body["mode"] == "mock"

    me = app_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "admin"

    # Change password
    ch = app_client.post(
        "/api/auth/change-password",
        json={"current_password": "irivadmin", "new_password": "newsecurepassword123"},
    )
    assert ch.status_code == 200
    assert app_client.get("/api/auth/me").json()["must_change_password"] is False

    # Logout and re-login with new password
    assert app_client.post("/api/auth/logout").status_code == 200
    assert app_client.get("/api/auth/me").status_code == 401

    assert (
        app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"}).status_code
        == 401
    )
    assert (
        app_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "newsecurepassword123"},
        ).status_code
        == 200
    )


def test_login_rate_limiting(app_client: TestClient) -> None:
    for _ in range(5):
        r = app_client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert r.status_code == 401
    blocked = app_client.post("/api/auth/login", json={"username": "admin", "password": "irivadmin"})
    assert blocked.status_code == 429
