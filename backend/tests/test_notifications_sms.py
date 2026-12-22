"""Automated tests for v1.2 Unified Notification Engine & 4G SMS Alert/Remote Command."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.modules.notifications.notification_service import normalize_phone
from app.modules.notifications.senders import MASKED_SECRET_VALUE


def test_phone_normalization() -> None:
    assert normalize_phone("081-234-5678") == "+66812345678"
    assert normalize_phone("+66 81 234 5678") == "+66812345678"
    assert normalize_phone("66812345678") == "+66812345678"


def test_notification_channels_crud_masking_and_test_dispatch(authed_client: TestClient) -> None:
    channel_specs = [
        ("Ops Telegram", "telegram", {"bot_token": "111:SECRET_TG", "chat_id": "-100999"}),
        ("LINE Group", "line", {"channel_access_token": "SECRET_LINE_TOK", "to": "C9999"}),
        ("Discord Hook", "webhook", {"url": "https://example.com/hook", "auth_header": "Bearer SECRET_WH"}),
        ("Factory MQTT", "mqtt", {"broker": "192.168.1.50", "port": 1883, "topic": "iriv/alarms", "username": "iriv", "password": "SECRET_MQTT"}),
        ("Plant SMTP", "smtp", {"host": "smtp.example.com", "port": 587, "from_email": "iriv@example.com", "to_emails": "ops@example.com", "username": "iriv", "password": "SECRET_SMTP"}),
        ("Emergency SMS", "sms", {"recipients": ["+66812345678"]}),
    ]

    created_ids = []
    for name, ctype, cfg in channel_specs:
        r = authed_client.post(
            "/api/notifications/channels",
            json={"name": name, "channel_type": ctype, "enabled": True, "config": cfg, "events": ["alarm", "watchdog"], "min_severity": "warning"},
        )
        assert r.status_code == 201, r.text
        ch = r.json()["channel"]
        created_ids.append(ch["id"])
        # Verify secrets are masked in response
        if ctype == "telegram":
            assert ch["config"]["bot_token"] == MASKED_SECRET_VALUE
        if ctype == "line":
            assert ch["config"]["channel_access_token"] == MASKED_SECRET_VALUE
        # Send test through each channel
        t = authed_client.post(f"/api/notifications/channels/{ch['id']}/test")
        assert t.status_code == 200
        assert t.json()["ok"] is True

    # Updating channel with masked placeholder must preserve real secret in DB
    tg_id = created_ids[0]
    upd = authed_client.put(
        f"/api/notifications/channels/{tg_id}",
        json={"name": "Ops Telegram Renamed", "config": {"bot_token": MASKED_SECRET_VALUE, "chat_id": "-100888"}},
    )
    assert upd.status_code == 200
    raw = authed_client.app.state.container.db.get_notification_channel(tg_id)  # type: ignore[attr-defined]
    assert raw["config"]["bot_token"] == "111:SECRET_TG"
    assert raw["config"]["chat_id"] == "-100888"


def test_alarm_trigger_and_offline_retry_queue_recovery(authed_client: TestClient) -> None:
    # Create one failing channel (simulating WAN offline) and one working SMS channel
    r_fail = authed_client.post(
        "/api/notifications/channels",
        json={
            "name": "Offline Webhook",
            "channel_type": "webhook",
            "enabled": True,
            "config": {"url": "https://example.com/hook", "_mock_force_fail": True},
            "events": ["alarm"],
            "min_severity": "warning",
        },
    )
    fail_id = r_fail.json()["channel"]["id"]

    # Trigger external alarm -> enqueues delivery
    trig = authed_client.post(
        "/api/oled/alarms/trigger",
        json={"title": "TEMP CRIT", "message": "Chiller > 80 C", "severity": "critical", "buzzer_pattern": "none"},
    )
    assert trig.status_code == 200

    container = authed_client.app.state.container  # type: ignore[attr-defined]
    asyncio.run(container.notifications.process_due_queue())

    q = authed_client.get("/api/notifications/queue?status=failed").json()["items"]
    assert len(q) == 1
    assert q[0]["channel_id"] == fail_id
    assert q[0]["attempts"] == 1

    # Remove simulated failure & trigger retry -> delivers cleanly
    authed_client.put(
        f"/api/notifications/channels/{fail_id}",
        json={"config": {"url": "https://example.com/hook", "_mock_force_fail": False}},
    )
    retry = authed_client.post("/api/notifications/queue/retry")
    assert retry.status_code == 200
    assert retry.json()["data"]["processed_count"] >= 1

    sent = authed_client.get("/api/notifications/queue?status=sent").json()["items"]
    assert len(sent) == 1


def test_sms_send_and_remote_commands_whitelist_and_pin(authed_client: TestClient) -> None:
    # Manual Thai SMS send
    send_res = authed_client.post(
        "/api/notifications/sms/send",
        json={"phone": "+66812345678", "message": "แจ้งเตือน: อุณหภูมิสูง 78 C"},
    )
    assert send_res.status_code == 200
    assert send_res.json()["ok"] is True

    # Configure SMS Remote Command with whitelist + PIN
    cfg_res = authed_client.put(
        "/api/notifications/sms/config",
        json={
            "enabled": True,
            "whitelist": ["081-234-5678"],
            "pin": "4321",
            "allow_status": True,
            "allow_reboot": True,
            "allow_4g_reset": True,
            "allow_tunnel": True,
            "poll_interval_seconds": 20,
        },
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["data"]["config"]["pin"] == "••••"

    # 1. Unauthorized sender rejected
    unauth = authed_client.post(
        "/api/notifications/sms/simulate-inbound",
        json={"phone": "+66999999999", "message": "4321 STATUS"},
    )
    assert unauth.status_code == 200
    assert unauth.json()["data"]["results"][0]["command"] == "REJECTED_UNAUTH"

    # 2. Authorized sender with wrong PIN rejected
    bad_pin = authed_client.post(
        "/api/notifications/sms/simulate-inbound",
        json={"phone": "+66812345678", "message": "0000 STATUS"},
    )
    assert bad_pin.json()["data"]["results"][0]["command"] == "REJECTED_PIN"

    # 3. Authorized sender (+66 format matching 081-234-5678!) with valid PIN executes STATUS
    ok_status = authed_client.post(
        "/api/notifications/sms/simulate-inbound",
        json={"phone": "+66812345678", "message": "4321 STATUS"},
    )
    res0 = ok_status.json()["data"]["results"][0]
    assert res0["command"] == "STATUS"
    assert "4G:" in res0["reply"]

    # 4. TUNNEL START via SMS returns URL + passcode
    ok_tun = authed_client.post(
        "/api/notifications/sms/simulate-inbound",
        json={"phone": "0812345678", "message": "PIN 4321 TUNNEL START"},
    )
    res_t = ok_tun.json()["data"]["results"][0]
    assert res_t["command"] == "TUNNEL_START"
    assert "trycloudflare.com" in res_t["reply"]

    msgs = authed_client.get("/api/notifications/sms/messages").json()["messages"]
    assert len(msgs) >= 5
