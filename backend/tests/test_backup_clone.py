"""Automated tests for v1.2 Config Backup, Restore, and Sanitized Clone Profile."""

from __future__ import annotations

import copy

from fastapi.testclient import TestClient

from app.modules.backup.backup_service import REDACTED_SENTINEL


def test_clone_profile_sanitizes_secrets_and_omits_board_identity(authed_client: TestClient) -> None:
    # Seed a channel with secret bot_token + APN with password + static_pdp_ip
    ch_resp = authed_client.post(
        "/api/notifications/channels",
        json={
            "name": "Ops Telegram",
            "channel_type": "telegram",
            "enabled": True,
            "config": {"bot_token": "123456:SUPERSECRET", "chat_id": "-10012345"},
            "events": ["alarm"],
            "min_severity": "warning",
        },
    )
    assert ch_resp.status_code == 201

    apn_resp = authed_client.post(
        "/api/cellular/profiles",
        json={
            "name": "Factory Fixed IP",
            "carrier": "AIS",
            "apn": "private.factory.apn",
            "pdp_type": "IP",
            "auth_type": "PAP",
            "username": "user1",
            "password": "apn_secret_password",
            "static_pdp_ip": "10.99.88.77",
            "network_mode": "LTE",
            "roaming_enabled": False,
        },
    )
    assert apn_resp.status_code == 201

    exp = authed_client.post("/api/backup/export", json={"mode": "clone"})
    assert exp.status_code == 200
    bundle = exp.json()["bundle"]
    assert bundle["mode"] == "clone"
    assert bundle["encrypted"] is False
    assert bundle["source_board"]["hostname"] == ""

    # Verify secrets and per-board static_pdp_ip / OLED API key were sanitized
    data = bundle["data"]
    assert data["oled"]["push_api"]["api_key"] == ""
    exported_ch = next(c for c in data["notification_channels"] if c["name"] == "Ops Telegram")
    assert exported_ch["config"]["bot_token"] == REDACTED_SENTINEL
    exported_apn = next(p for p in data["apn_profiles"] if p["name"] == "Factory Fixed IP")
    assert exported_apn["static_pdp_ip"] == ""
    assert exported_apn["password"] == REDACTED_SENTINEL

    # Dry-run preview works and warns about redacted secrets
    prev = authed_client.post("/api/backup/preview", json={"bundle": bundle})
    assert prev.status_code == 200
    assert prev.json()["ok"] is True
    assert prev.json()["summary"]["notification_channels"]["redacted_secrets"] == 1
    assert len(prev.json()["warnings"]) >= 1

    # Restore preserves existing secret in DB when incoming is __REDACTED__
    rest = authed_client.post("/api/backup/restore", json={"bundle": bundle, "sections": ["notification_channels", "oled"]})
    assert rest.status_code == 200
    assert rest.json()["ok"] is True
    raw_channels = authed_client.app.state.container.db.list_notification_channels()  # type: ignore[attr-defined]
    restored_ch = next(c for c in raw_channels if c["name"] == "Ops Telegram")
    assert restored_ch["config"]["bot_token"] == "123456:SUPERSECRET"


def test_full_encrypted_backup_roundtrip_and_tamper_detection(authed_client: TestClient) -> None:
    # Short passphrase rejected
    bad = authed_client.post("/api/backup/export", json={"mode": "full_encrypted", "passphrase": "short"})
    assert bad.status_code == 400

    # Create a secret channel & export encrypted
    authed_client.post(
        "/api/notifications/channels",
        json={
            "name": "LINE Plant",
            "channel_type": "line",
            "enabled": True,
            "config": {"channel_access_token": "LINE_TOKEN_XYZ", "to": "C12345678"},
            "events": ["alarm"],
            "min_severity": "critical",
        },
    )

    exp = authed_client.post(
        "/api/backup/export",
        json={"mode": "full_encrypted", "passphrase": "MyStrongPassword!2026"},
    )
    assert exp.status_code == 200
    bundle = exp.json()["bundle"]
    assert bundle["encrypted"] is True
    assert "data" not in bundle
    assert "ciphertext_b64" in bundle

    # Wrong passphrase fails
    wrong = authed_client.post(
        "/api/backup/preview",
        json={"bundle": bundle, "passphrase": "WrongPassword999"},
    )
    assert wrong.status_code == 400

    # Tampered ciphertext fails AES-GCM authentication tag
    tampered = copy.deepcopy(bundle)
    tampered["ciphertext_b64"] = "AAAA" + tampered["ciphertext_b64"][4:]
    tamper_res = authed_client.post(
        "/api/backup/preview",
        json={"bundle": tampered, "passphrase": "MyStrongPassword!2026"},
    )
    assert tamper_res.status_code == 400

    # Delete channel, then restore from encrypted backup -> secret recovered verbatim!
    ch_id = authed_client.get("/api/notifications/channels").json()["channels"][0]["id"]
    authed_client.delete(f"/api/notifications/channels/{ch_id}")
    assert len(authed_client.get("/api/notifications/channels").json()["channels"]) == 0

    rest = authed_client.post(
        "/api/backup/restore",
        json={"bundle": bundle, "passphrase": "MyStrongPassword!2026"},
    )
    assert rest.status_code == 200
    raw_channels = authed_client.app.state.container.db.list_notification_channels()  # type: ignore[attr-defined]
    assert len(raw_channels) == 1
    assert raw_channels[0]["config"]["channel_access_token"] == "LINE_TOKEN_XYZ"


def test_support_role_blocked_from_backup_endpoints(authed_client: TestClient) -> None:
    start = authed_client.post("/api/remote/tunnel/start", json={"mode": "quick", "duration_minutes": 30, "enable_support_passcode": True})
    assert start.status_code == 200
    code = start.json()["support_passcode"]
    authed_client.post("/api/auth/logout")
    authed_client.post("/api/auth/login", json={"username": "support", "password": code})

    assert authed_client.post("/api/backup/export", json={"mode": "clone"}).status_code == 403
    assert authed_client.post("/api/backup/preview", json={"bundle": {}}).status_code == 403
    assert authed_client.post("/api/backup/restore", json={"bundle": {}}).status_code == 403
