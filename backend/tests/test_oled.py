"""Automated tests for the IRIV Manager OLED Display Controller module."""

from __future__ import annotations

import base64
import io
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.database import Database
from app.modules.oled import nodered_oled as nodered_oled_mod
from app.modules.oled.nodered_oled import NodeRedOledManager
from app.modules.oled.oled_button import parse_gpiomon_edge
from app.modules.oled.oled_driver import pack_image_to_pages


def _make_sample_png_b64(width: int = 64, height: int = 64) -> str:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for y in range(10, height - 10):
        for x in range(10, width - 10):
            img.putpixel((x, y), (20, 20, 20, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def test_oled_status_preview_and_overview(authed_client: TestClient) -> None:
    st_resp = authed_client.get("/api/oled/status")
    assert st_resp.status_code == 200
    st = st_resp.json()
    assert st["mode"] == "mock"
    assert st["state"] == "ACTIVE"
    assert st["driver_ready"] is True
    assert st["config"]["hardware"]["i2c_bus"] == 1
    assert st["config"]["hardware"]["i2c_address"] == "0x3c"
    assert st["config"]["hardware"]["driver"] == "ssd1306"
    assert st["config"]["push_api"]["api_key"].startswith("iriv_oled_")
    assert st["preview_data_url"].startswith("data:image/png;base64,")

    png_resp = authed_client.get("/api/oled/preview.png")
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(png_resp.content)) as im:
        assert im.size == (128, 64)

    ov_resp = authed_client.get("/api/system/overview")
    assert ov_resp.status_code == 200
    modules = {m["id"]: m for m in ov_resp.json()["modules"]}
    assert "oled" in modules
    assert modules["oled"]["status"] == "ACTIVE"
    assert modules["oled"]["summary"]["resolution"] == "128x64"


def test_oled_hardware_reconfig_and_i2c_scan(authed_client: TestClient) -> None:
    scan_resp = authed_client.post("/api/oled/hardware/scan")
    assert scan_resp.status_code == 200
    buses = scan_resp.json()["buses"]
    assert any(
        b["bus"] == 1 and any(d["address"] == "0x3c" and d["is_oled"] for d in b["devices"])
        for b in buses
    )

    # Invalid hex address must fail validation
    bad_resp = authed_client.put(
        "/api/oled/hardware",
        json={"i2c_bus": 1, "i2c_address": "0x99", "driver": "ssd1306", "width": 128, "height": 64, "rotation": 0},
    )
    assert bad_resp.status_code == 422

    # Switch to SH1106 128x32 rotated 180 deg
    ok_resp = authed_client.put(
        "/api/oled/hardware",
        json={"i2c_bus": 1, "i2c_address": "0x3d", "driver": "sh1106", "width": 128, "height": 32, "rotation": 180},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["data"]["hardware"]["driver"] == "sh1106"

    png_resp = authed_client.get("/api/oled/preview.png")
    with Image.open(io.BytesIO(png_resp.content)) as im:
        assert im.size == (128, 32)
        packed = pack_image_to_pages(im, 128, 32)
        assert len(packed) == 128 * 4


def test_oled_pages_qr_sources_and_controls(authed_client: TestClient) -> None:
    # Jump through every built-in page
    for page_id in ("system", "network", "cellular", "remote", "custom_text", "qr_code", "logo"):
        resp = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": page_id})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        st = authed_client.get("/api/oled/status").json()
        assert st["current_page"] == page_id

    # Exercise all QR payload sources
    for qr_source in ("webui", "wifi_ap", "remote", "custom"):
        upd = authed_client.put(
            "/api/oled/config",
            json={
                "qr_code": {
                    "source": qr_source,
                    "custom_content": "https://cytron.io/iriv",
                    "label": f"QR {qr_source}",
                }
            },
        )
        assert upd.status_code == 200
        go = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "qr_code"})
        assert go.status_code == 200

    # Test pattern, prev/next, power off/on
    assert authed_client.post("/api/oled/control", json={"action": "test_pattern"}).json()["ok"] is True
    assert authed_client.get("/api/oled/status").json()["current_page"] == "test_pattern"

    assert authed_client.post("/api/oled/control", json={"action": "next_page"}).json()["ok"] is True
    assert authed_client.post("/api/oled/control", json={"action": "prev_page"}).json()["ok"] is True

    assert authed_client.post("/api/oled/control", json={"action": "power_off"}).json()["ok"] is True
    assert authed_client.get("/api/oled/status").json()["state"] == "OFF"

    assert authed_client.post("/api/oled/control", json={"action": "power_on"}).json()["ok"] is True
    assert authed_client.get("/api/oled/status").json()["state"] == "ACTIVE"


def test_oled_logo_upload_and_delete(authed_client: TestClient) -> None:
    sample_b64 = _make_sample_png_b64()
    up = authed_client.post(
        "/api/oled/logo",
        json={"image_b64": sample_b64, "threshold": 120, "dither": True, "invert": False},
    )
    assert up.status_code == 200
    logo = up.json()["data"]["logo"]
    assert logo["has_custom_logo"] is True
    assert len(logo["image_b64"]) > 20

    # Verify stored logo is 128x64 PNG
    raw = base64.b64decode(logo["image_b64"])
    with Image.open(io.BytesIO(raw)) as im:
        assert im.size == (128, 64)

    # Display logo page
    go = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "logo"})
    assert go.status_code == 200

    # Delete / reset logo
    dl = authed_client.delete("/api/oled/logo")
    assert dl.status_code == 200
    st = authed_client.get("/api/oled/status").json()
    assert st["config"]["logo"]["has_custom_logo"] is False


def test_oled_burn_in_and_virtual_button(authed_client: TestClient) -> None:
    oled_svc = authed_client.app.state.container.oled
    now = time.monotonic()

    # Initially ACTIVE
    assert oled_svc.evaluate_power_state(now) == "ACTIVE"
    # After dim_after_seconds (default 60s) -> DIMMED
    assert oled_svc.evaluate_power_state(now + 65) == "DIMMED"
    # After sleep_after_seconds (default 300s) -> SLEEPING
    assert oled_svc.evaluate_power_state(now + 305) == "SLEEPING"

    # Put to sleep via control API, then wake with simulated short press
    assert authed_client.post("/api/oled/control", json={"action": "sleep"}).status_code == 200
    assert authed_client.get("/api/oled/status").json()["state"] == "SLEEPING"

    btn_short = authed_client.post(
        "/api/oled/control",
        json={"action": "simulate_button", "press_type": "short"},
    )
    assert btn_short.status_code == 200
    assert authed_client.get("/api/oled/status").json()["state"] == "ACTIVE"

    # Long press toggles power OFF -> ON
    authed_client.post("/api/oled/control", json={"action": "simulate_button", "press_type": "long"})
    assert authed_client.get("/api/oled/status").json()["state"] == "OFF"

    authed_client.post("/api/oled/control", json={"action": "simulate_button", "press_type": "long"})
    assert authed_client.get("/api/oled/status").json()["state"] == "ACTIVE"


def test_oled_push_api_auth_ttl_and_key_rotation(authed_client: TestClient) -> None:
    st = authed_client.get("/api/oled/status").json()
    api_key = st["config"]["push_api"]["api_key"]

    # Create unauthenticated client against same app to test X-API-Key auth
    unauth = TestClient(authed_client.app)

    # Missing key -> 401
    r_no_key = unauth.post("/api/oled/push", json={"title": "TEST", "message": "Hello"})
    assert r_no_key.status_code == 401

    # Wrong key -> 401
    r_bad_key = unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": "wrong-key"},
        json={"title": "TEST", "message": "Hello"},
    )
    assert r_bad_key.status_code == 401

    # Put OLED to sleep first, then send Alert with valid key -> wakes screen!
    authed_client.post("/api/oled/control", json={"action": "sleep"})
    assert authed_client.get("/api/oled/status").json()["state"] == "SLEEPING"

    r_ok = unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": api_key},
        json={"title": "PLC ALARM", "message": "Pump 1 Fault\nCheck Valve", "priority": "alert", "ttl_seconds": 30},
    )
    assert r_ok.status_code == 200
    st_after = authed_client.get("/api/oled/status").json()
    assert st_after["state"] == "ACTIVE"
    assert st_after["current_page"] == "override"
    assert st_after["active_override"]["title"] == "PLC ALARM"
    assert st_after["active_override"]["priority"] == "alert"

    # Clear override via API key
    r_clr = unauth.delete("/api/oled/push", headers={"X-API-Key": api_key})
    assert r_clr.status_code == 200
    assert authed_client.get("/api/oled/status").json()["active_override"] is None

    # Regenerate API key -> old key rejected, new key accepted
    regen = authed_client.post("/api/oled/push-api/regenerate-key")
    assert regen.status_code == 200
    new_key = regen.json()["data"]["api_key"]
    assert new_key != api_key

    assert unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": api_key},
        json={"title": "OLD", "message": "Should fail"},
    ).status_code == 401

    assert unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": new_key},
        json={"title": "NEW", "message": "Works!"},
    ).status_code == 200

    # Disabling Push API rejects API key with 403
    authed_client.put(
        "/api/oled/config",
        json={"push_api": {"enabled": False, "allow_localhost_no_key": False, "default_ttl_seconds": 15}},
    )
    assert unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": new_key},
        json={"title": "BLOCKED", "message": "Disabled"},
    ).status_code == 403


def test_oled_api_nodered_restore_and_takeover(authed_client: TestClient) -> None:
    # Auto-takeover runs on startup in mock mode -> starts taken over & ACTIVE
    st0 = authed_client.get("/api/oled/status").json()
    assert st0["nodered"]["taken_over"] is True
    assert st0["state"] == "ACTIVE"

    # Restore hands control back to Node-RED -> state becomes RELEASED
    res_restore = authed_client.post("/api/oled/nodered/restore")
    assert res_restore.status_code == 200
    assert res_restore.json()["ok"] is True

    st1 = authed_client.get("/api/oled/status").json()
    assert st1["state"] == "RELEASED"
    assert st1["nodered"]["released_to_nodered"] is True

    # Control actions refused while released to Node-RED
    ctrl_blocked = authed_client.post("/api/oled/control", json={"action": "next_page"})
    assert ctrl_blocked.json()["ok"] is False

    # Take over again -> resumes ACTIVE control
    res_takeover = authed_client.post("/api/oled/nodered/takeover")
    assert res_takeover.status_code == 200
    assert res_takeover.json()["ok"] is True

    st2 = authed_client.get("/api/oled/status").json()
    assert st2["state"] == "ACTIVE"
    assert st2["nodered"]["taken_over"] is True
    assert st2["nodered"]["released_to_nodered"] is False


def test_nodered_oled_real_flows_auto_takeover_and_safe_restore(tmp_path: Path, monkeypatch) -> None:
    """Verify NodeRedOledManager edits ONLY OLED nodes, preserves PLC flows, backs up, and restores safely."""
    monkeypatch.setattr(nodered_oled_mod, "_run_cmd", lambda cmd, timeout=15: (0, "active", ""))

    db = Database(tmp_path / "nr_oled_test.db")
    db.init_schema()

    flows_file = tmp_path / "flows.json"
    sample_flows = [
        {"id": "tab-oled", "type": "tab", "label": "OLED"},
        {"id": "tab-plc", "type": "tab", "label": "PLC"},
        {"id": "cfg-oled-1", "type": "oled-config", "name": "IRIV OLED", "i2cBus": "1", "address": "3c", "width": "128", "height": "64"},
        {"id": "node-str-1", "type": "String", "z": "tab-oled", "name": "Draw IP", "display": "cfg-oled-1"},
        {"id": "node-clr-1", "type": "Clear", "z": "tab-oled", "name": "Clear", "display": "cfg-oled-1"},
        {"id": "node-exec-1", "type": "exec", "z": "tab-oled", "name": "Legacy OLED Py", "command": "python3 /opt/oled_status.py"},
        {"id": "node-btn-1", "type": "rpi-gpio in", "z": "tab-oled", "name": "User Button", "pin": "7", "intype": "up"},
        {"id": "node-buz-1", "type": "rpi-gpio out", "z": "tab-oled", "name": "Onboard Buzzer", "pin": "35"},
        {"id": "node-di-1", "type": "rpi-gpio in", "z": "tab-plc", "name": "DI0 Sensor", "pin": "11", "intype": "up"},
        {"id": "node-plc-1", "type": "modbus-read", "z": "tab-plc", "name": "Read Tank Level"},
    ]
    flows_file.write_text(json.dumps(sample_flows, indent=2), encoding="utf-8")

    mgr = NodeRedOledManager(db=db, mode="hardware", nodered_search_globs=[str(flows_file)])
    info = mgr.inspect()
    assert info["detected"] is True
    assert info["active_conflict"] is True
    assert info["detected_hw_hint"]["i2c_bus"] == 1
    assert info["detected_hw_hint"]["i2c_address"] == "0x3c"
    matched_ids = {m["id"] for m in info["matched_nodes"]}
    assert matched_ids == {"cfg-oled-1", "node-str-1", "node-clr-1", "node-exec-1", "node-btn-1", "node-buz-1"}
    assert "node-plc-1" not in matched_ids
    assert "node-di-1" not in matched_ids

    # Auto-takeover disables only OLED nodes and creates timestamped backup
    res_to = mgr.takeover_sync(is_auto=True)
    assert res_to["ok"] is True
    assert res_to["status"]["taken_over"] is True
    assert res_to["status"]["active_conflict"] is False
    backup_path = Path(res_to["status"]["backup_path"])
    assert backup_path.is_file()

    after_to = {n["id"]: n for n in json.loads(flows_file.read_text(encoding="utf-8"))}
    for oid in matched_ids:
        assert after_to[oid].get("d") is True
    assert after_to["node-plc-1"].get("d") is not True

    # Simulate user editing their PLC flow AFTER takeover
    edited_flows = json.loads(flows_file.read_text(encoding="utf-8"))
    for n in edited_flows:
        if n["id"] == "node-plc-1":
            n["name"] = "Read Tank Level v2 (User Edited)"
    flows_file.write_text(json.dumps(edited_flows, indent=2), encoding="utf-8")

    # Restore re-enables OLED nodes WITHOUT losing the user's PLC edit!
    res_rs = mgr.restore_sync()
    assert res_rs["ok"] is True
    assert res_rs["status"]["released_to_nodered"] is True

    after_rs = {n["id"]: n for n in json.loads(flows_file.read_text(encoding="utf-8"))}
    for oid in matched_ids:
        assert after_rs[oid].get("d") is False
    assert after_rs["node-plc-1"]["name"] == "Read Tank Level v2 (User Edited)"

    db.close()


def test_parse_gpiomon_v1_and_v2_edges() -> None:
    assert parse_gpiomon_edge("event: FALLING EDGE offset: 4 timestamp: [1734410000.123456789]") == "falling"
    assert parse_gpiomon_edge("event:  RISING EDGE offset: 4 timestamp: [1734410000.523456789]") == "rising"
    assert parse_gpiomon_edge("1734410000.123456789\tfalling\tgpiochip0 4") == "falling"
    assert parse_gpiomon_edge("1734410000.523456789\trising\tgpiochip0 4") == "rising"
    assert parse_gpiomon_edge("") is None


def test_oled_buzzer_feedback_and_api(authed_client: TestClient) -> None:
    st0 = authed_client.get("/api/oled/status").json()
    api_key = st0["config"]["push_api"]["api_key"]
    assert st0["buzzer"]["gpio_pin"] == 19
    before_beeps = st0["buzzer"]["beep_count"]

    # Physical button press triggers tactile buzzer click
    authed_client.post("/api/oled/control", json={"action": "simulate_button", "press_type": "short"})
    st1 = authed_client.get("/api/oled/status").json()
    assert st1["buzzer"]["beep_count"] == before_beeps + 1

    # API key beep & silence
    unauth = TestClient(authed_client.app)
    assert unauth.post("/api/oled/buzzer/beep", json={"pattern": "double"}).status_code == 401
    r_beep = unauth.post(
        "/api/oled/buzzer/beep",
        headers={"X-API-Key": api_key},
        json={"pattern": "double"},
    )
    assert r_beep.status_code == 200
    assert r_beep.json()["data"]["buzzer"]["beep_count"] == before_beeps + 2

    # Push message with buzzer_pattern plays buzzer too
    r_push = unauth.post(
        "/api/oled/push",
        headers={"X-API-Key": api_key},
        json={"title": "BEEP MSG", "message": "Hello", "buzzer_pattern": "single"},
    )
    assert r_push.status_code == 200
    assert authed_client.get("/api/oled/status").json()["buzzer"]["beep_count"] == before_beeps + 3

    # Silence endpoint works
    assert unauth.post("/api/oled/buzzer/silence", headers={"X-API-Key": api_key}).status_code == 200

    # Global mute suppresses beeps
    authed_client.put(
        "/api/oled/config",
        json={
            "buzzer": {
                "enabled": True,
                "gpio_chip": "auto",
                "gpio_pin": 19,
                "active_high": True,
                "beep_on_button": True,
                "button_short_ms": 60,
                "button_long_ms": 160,
                "mute": True,
            }
        },
    )
    cnt_before_mute = authed_client.get("/api/oled/status").json()["buzzer"]["beep_count"]
    authed_client.post("/api/oled/control", json={"action": "simulate_button", "press_type": "short"})
    assert authed_client.get("/api/oled/status").json()["buzzer"]["beep_count"] == cnt_before_mute


def test_oled_alarm_rules_crud_evaluation_and_button_ack(authed_client: TestClient) -> None:
    import asyncio

    # Seeded default templates exist (8 disabled rules)
    ov = authed_client.get("/api/oled/alarms").json()
    assert len(ov["rules"]) >= 8
    assert all(r["enabled"] is False for r in ov["rules"])

    # Create a new enabled rule for high SoC temp
    cr = authed_client.post(
        "/api/oled/alarms/rules",
        json={
            "name": "Lab Overheat",
            "enabled": True,
            "metric": "temperature_c",
            "operator": ">=",
            "threshold": 70.0,
            "duration_seconds": 5,
            "cooldown_seconds": 60,
            "severity": "critical",
            "oled_title": "OVERHEAT",
            "oled_message": "Temp={value}C > {threshold}C",
            "show_on_oled": True,
            "oled_ttl_seconds": 0,
            "buzzer_pattern": "alarm",
            "buzzer_repeat_interval": 10,
        },
    )
    assert cr.status_code == 200
    rule_id = cr.json()["data"]["rule"]["id"]

    # Deterministic rule evaluation with duration debounce
    oled_svc = authed_client.app.state.container.oled
    beeps_before = oled_svc.buzzer.beep_count
    t0 = time.monotonic()
    fired1 = asyncio.run(oled_svc.alarms.evaluate_rules({"temperature_c": 78.5}, now=t0))
    assert fired1 == []  # Duration (5s) not yet met

    fired2 = asyncio.run(oled_svc.alarms.evaluate_rules({"temperature_c": 78.5}, now=t0 + 6.0))
    assert len(fired2) == 1
    assert oled_svc.buzzer.beep_count > beeps_before

    st_alarm = authed_client.get("/api/oled/status").json()
    assert st_alarm["current_page"] == "alarm"
    assert len(st_alarm["active_alarms"]) == 1
    assert st_alarm["active_alarms"][0]["title"] == "OVERHEAT"
    assert "78.5C" in st_alarm["active_alarms"][0]["message"]

    # Pressing physical GPIO 4 button acknowledges & silences active alarm immediately!
    authed_client.post("/api/oled/control", json={"action": "simulate_button", "press_type": "short"})
    st_acked = authed_client.get("/api/oled/status").json()
    assert st_acked["active_alarms"] == []
    assert st_acked["current_page"] == "override"
    assert st_acked["active_override"]["title"] == "ALARM ACK OK"
    assert authed_client.get("/api/oled/alarms").json()["last_ack"]["by"] == "gpio_button"

    # Cooldown must be reset on ACK so a still-high metric does NOT re-trigger 2s later!
    t_after_ack = time.monotonic() + 2.0
    re_fired = asyncio.run(oled_svc.alarms.evaluate_rules({"temperature_c": 78.5}, now=t_after_ack))
    assert re_fired == []
    assert authed_client.get("/api/oled/status").json()["active_alarms"] == []

    # Test-fire rule via API, then delete rule (auto-clears active alarm)
    tr = authed_client.post(f"/api/oled/alarms/rules/{rule_id}/test")
    assert tr.status_code == 200
    assert len(authed_client.get("/api/oled/status").json()["active_alarms"]) == 1

    dl = authed_client.delete(f"/api/oled/alarms/rules/{rule_id}")
    assert dl.status_code == 200
    assert authed_client.get("/api/oled/status").json()["active_alarms"] == []


def test_oled_external_alarm_trigger_and_ack_api(authed_client: TestClient) -> None:
    api_key = authed_client.get("/api/oled/status").json()["config"]["push_api"]["api_key"]
    unauth = TestClient(authed_client.app)

    # Unauthenticated blocked
    assert unauth.post(
        "/api/oled/alarms/trigger",
        json={"title": "PLC TRIP", "message": "Pump 2"},
    ).status_code == 401

    # Put OLED to sleep first, then trigger external critical latched alarm via API key
    authed_client.post("/api/oled/control", json={"action": "sleep"})
    assert authed_client.get("/api/oled/status").json()["state"] == "SLEEPING"

    r_trig = unauth.post(
        "/api/oled/alarms/trigger",
        headers={"X-API-Key": api_key},
        json={
            "title": "PLC TRIP",
            "message": "Pump 2 Overload\nReset Relay",
            "severity": "critical",
            "buzzer_pattern": "alarm",
            "buzzer_repeat_interval": 10,
            "ttl_seconds": 0,
            "show_on_oled": True,
        },
    )
    assert r_trig.status_code == 200
    alarm_id = r_trig.json()["data"]["alarm"]["id"]

    st = authed_client.get("/api/oled/status").json()
    assert st["state"] == "ACTIVE"
    assert st["current_page"] == "alarm"
    assert any(a["id"] == alarm_id and a["remaining_seconds"] is None for a in st["active_alarms"])

    # Acknowledge via API key
    r_ack = unauth.post(
        "/api/oled/alarms/ack",
        headers={"X-API-Key": api_key},
        json={"alarm_id": alarm_id},
    )
    assert r_ack.status_code == 200
    assert authed_client.get("/api/oled/status").json()["active_alarms"] == []


def test_oled_webui_qr_defaults_to_ap_and_switches_interfaces(authed_client: TestClient) -> None:
    st0 = authed_client.get("/api/oled/status").json()
    # Default Web UI QR uses "auto" (wlan0 -> eth0 -> eth1 -> cellular), resolving to AP 10.42.0.1 on Wi-Fi boards
    assert st0["wifi_available"] is True
    assert st0["config"]["qr_code"]["source"] == "webui"
    assert st0["config"]["qr_code"]["webui_interface"] == "auto"
    qr_targets = st0["webui_qr_targets"]
    assert qr_targets["selected_interface"] == "auto"
    assert qr_targets["resolved_interface"] == "wlan0"
    assert qr_targets["resolved_ip"] == "10.42.0.1"
    assert qr_targets["resolved_url"] == "http://10.42.0.1:8080"

    # Switch Web UI QR interface to eth0
    upd = authed_client.put(
        "/api/oled/config",
        json={"qr_code": {"source": "webui", "webui_interface": "eth0", "custom_content": "", "label": "Web eth0"}},
    )
    assert upd.status_code == 200
    st1 = authed_client.get("/api/oled/status").json()
    assert st1["config"]["qr_code"]["webui_interface"] == "eth0"
    assert st1["webui_qr_targets"]["selected_interface"] == "eth0"
    assert st1["webui_qr_targets"]["resolved_ip"] == st1["webui_qr_targets"]["ips"]["eth0"]
    assert st1["webui_qr_targets"]["resolved_url"].startswith(f"http://{st1['webui_qr_targets']['ips']['eth0']}:")

    # Switch to eth1, cellular, and auto and render QR cleanly
    for iface in ("eth1", "cellular", "auto"):
        r = authed_client.put(
            "/api/oled/config",
            json={"qr_code": {"source": "webui", "webui_interface": iface, "custom_content": "", "label": f"Web {iface}"}},
        )
        assert r.status_code == 200
        go = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "qr_code"})
        assert go.status_code == 200


def test_oled_non_wifi_qr_fallback_and_network_render(authed_client: TestClient) -> None:
    """On non-WiFi boards, prevent ghost 10.42.0.1 IP, auto-fallback QR to eth0, and render No Wi-Fi cleanly."""
    container = authed_client.app.state.container
    container.board_network._mock_wifi_available = False
    try:
        # 1. Default "auto" resolves to eth0 with NO ghost wlan0 IP
        st = authed_client.get("/api/oled/status").json()
        assert st["wifi_available"] is False
        assert st["webui_qr_targets"]["ips"]["wlan0"] == ""
        assert st["webui_qr_targets"]["resolved_interface"] == "eth0"
        assert st["webui_qr_targets"]["resolved_ip"] == "192.168.1.50"

        # 2. Even if config explicitly had legacy "wlan0", auto-fallback to eth0 when Wi-Fi hardware is absent
        authed_client.put(
            "/api/oled/config",
            json={"qr_code": {"source": "webui", "webui_interface": "wlan0", "custom_content": "", "label": "Web UI"}},
        )
        st2 = authed_client.get("/api/oled/status").json()
        assert st2["webui_qr_targets"]["resolved_interface"] == "eth0"
        assert st2["webui_qr_targets"]["resolved_ip"] == "192.168.1.50"

        # 3. wifi_ap QR renders "No Wi-Fi Hardware" screen cleanly (without crashing or generating a dead QR)
        authed_client.put(
            "/api/oled/config",
            json={"qr_code": {"source": "wifi_ap", "webui_interface": "auto", "custom_content": "", "label": "Wi-Fi AP"}},
        )
        go_qr = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "qr_code"})
        assert go_qr.status_code == 200

        # 4. Network page renders cleanly without W(AP):--
        go_net = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "network"})
        assert go_net.status_code == 200
    finally:
        container.board_network._mock_wifi_available = True


def test_i2c_uu_parsing_and_hdmi_ddc_skip(tmp_path: Path, monkeypatch) -> None:
    """Verify i2cdetect UU cells (kernel-bound RTC/ADC) are parsed accurately and HDMI DDC buses are skipped."""
    import subprocess
    import app.modules.oled.oled_driver as drv_mod

    sample_grid = (
        "     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f\n"
        "00:                         -- -- -- -- -- -- -- --\n"
        "10: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n"
        "20: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n"
        "30: -- -- -- -- -- -- -- -- -- -- -- -- 3c -- -- --\n"
        "40: -- -- -- -- -- -- -- -- UU -- -- -- -- -- -- --\n"
        "50: -- UU -- -- -- -- -- -- -- -- -- -- -- -- -- --\n"
        "60: 60 -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n"
        "70: -- -- -- -- -- -- -- --\n"
    )
    parsed = drv_mod.parse_i2cdetect_output(sample_grid)
    assert parsed == {0x3C: False, 0x48: True, 0x51: True, 0x60: False}

    # Build fake sysfs for:
    # - bus 1 (real Synopsys DesignWare I2C)
    # - bus 6 (udev symlink alias -> skip!)
    # - bus 10 (PCF85063 RTC bound to kernel)
    # - bus 13 (CM5 BCM2712 HDMI DDC 107d508200.i2c with of_node/compatible brcm,brcmstb-i2c -> skip!)
    # - bus 14 (CM5 HDMI DDC matched via of_node/compatible brcm,brcmstb-i2c -> skip!)
    # - bus 15 (DesignWare HDMI -> skip!)
    sys_i2c = tmp_path / "sys_i2c"
    sys_cls_i2c = tmp_path / "sys_class_i2c_dev"
    (sys_i2c / "i2c-1").mkdir(parents=True)
    (sys_i2c / "i2c-1" / "name").write_text("Synopsys DesignWare I2C adapter\n", encoding="utf-8")
    (sys_i2c / "i2c-10").mkdir(parents=True)
    (sys_i2c / "i2c-10" / "name").write_text("bcm2835 (i2c@7e205000)\n", encoding="utf-8")
    (sys_i2c / "10-0051").mkdir(parents=True)
    (sys_i2c / "10-0051" / "name").write_text("pcf85063\n", encoding="utf-8")
    (sys_i2c / "10-0051" / "driver").mkdir(parents=True)
    (sys_i2c / "i2c-13").mkdir(parents=True)
    (sys_i2c / "i2c-13" / "name").write_text("107d508200.i2c\n", encoding="utf-8")
    (sys_cls_i2c / "i2c-13" / "device" / "of_node").mkdir(parents=True)
    (sys_cls_i2c / "i2c-13" / "device" / "of_node" / "compatible").write_bytes(b"brcm,brcm2711-hdmi-i2c\x00brcm,brcmstb-i2c\x00")
    (sys_i2c / "i2c-14").mkdir(parents=True)
    (sys_i2c / "i2c-14" / "name").write_text("custom-bus-name\n", encoding="utf-8")
    (sys_cls_i2c / "i2c-14" / "device" / "of_node").mkdir(parents=True)
    (sys_cls_i2c / "i2c-14" / "device" / "of_node" / "compatible").write_bytes(b"brcm,brcmstb-i2c\x00")
    (sys_i2c / "i2c-15").mkdir(parents=True)
    (sys_i2c / "i2c-15" / "name").write_text("DesignWare HDMI\n", encoding="utf-8")

    monkeypatch.setattr(drv_mod, "SYS_I2C_DEVICES", sys_i2c)
    monkeypatch.setattr(drv_mod, "SYS_CLASS_I2C_DEV", sys_cls_i2c)
    monkeypatch.setattr(
        drv_mod.glob,
        "glob",
        lambda pat: ["/dev/i2c-1", "/dev/i2c-6", "/dev/i2c-10", "/dev/i2c-13", "/dev/i2c-14", "/dev/i2c-15"],
    )
    orig_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: True if str(self).replace("\\", "/") == "/dev/i2c-6" else orig_is_symlink(self),
    )
    monkeypatch.setattr(drv_mod.shutil, "which", lambda name: "/usr/sbin/i2cdetect" if name == "i2cdetect" else None)

    scanned_buses: list[str] = []

    def fake_run(cmd, **kw):
        bus_arg = cmd[-1]
        scanned_buses.append(bus_arg)
        if bus_arg == "1":
            return subprocess.CompletedProcess(cmd, 0, stdout=sample_grid, stderr="")
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=(
                "     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f\n"
                "50: -- UU -- -- -- -- -- -- -- -- -- -- -- -- -- --\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    buses = drv_mod.scan_i2c_buses(mock=False)
    assert scanned_buses == ["1", "10"]  # symlink bus 6 and HDMI DDC buses 13, 14, 15 all skipped!
    by_bus = {b["bus"]: {d["address"]: d for d in b["devices"]} for b in buses}
    assert set(by_bus.keys()) == {1, 10}
    assert by_bus[1]["0x3c"]["is_oled"] is True
    assert by_bus[1]["0x3c"]["in_use_by_kernel"] is False
    assert by_bus[1]["0x48"]["in_use_by_kernel"] is True
    assert by_bus[10]["0x51"]["in_use_by_kernel"] is True
    assert "PCF85063" in by_bus[10]["0x51"]["label"]


def test_nodered_oled_bcm7_rpi_gpiod_non_collision() -> None:
    """Verify BCM 7 (PiControl SPI0 CE1) on rpi-gpiod is NOT confused with Physical Pin 7 (GPIO 4 button)."""
    flows = [
        {"id": "tab-spi", "type": "tab", "label": "Industrial SPI"},
        {"id": "node-spi-ce1", "type": "rpi-gpiod in", "z": "tab-spi", "name": "SPI0 CE1 (BCM 7)", "pin": "7"},
        {"id": "node-gpiod-35", "type": "rpi-gpiod out", "z": "tab-spi", "name": "BCM 35", "pin": "35"},
        {"id": "node-gpiod-btn", "type": "rpi-gpiod in", "z": "tab-spi", "name": "Button BCM 4", "pin": "4"},
        {"id": "node-gpiod-buz", "type": "rpi-gpiod out", "z": "tab-spi", "name": "Buzzer BCM 19", "pin": "19"},
        {"id": "node-board-btn", "type": "rpi-gpio in", "z": "tab-spi", "name": "Board Pin 7", "pin": "7"},
        {"id": "node-board-buz", "type": "rpi-gpio out", "z": "tab-spi", "name": "Board Pin 35", "pin": "35"},
    ]
    matched, _ = NodeRedOledManager._extract_oled_nodes(flows, button_gpio_pin=4, buzzer_gpio_pin=19)
    matched_ids = {m["id"] for m in matched}
    assert "node-spi-ce1" not in matched_ids
    assert "node-gpiod-35" not in matched_ids
    assert {"node-gpiod-btn", "node-gpiod-buz", "node-board-btn", "node-board-buz"} == matched_ids


def test_gpio_consumer_v2_and_buzzer_v2_error_priority(monkeypatch) -> None:
    """Verify gpioinfo -c (v2) consumer inspection and buzzer v2 stderr reporting."""
    import subprocess
    import pytest
    from app.modules.oled import buzzer_controller as buz_mod
    from app.modules.oled import oled_button as btn_mod

    monkeypatch.setattr(btn_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "gpioinfo" else None)

    def fake_gpioinfo(cmd, **kw):
        if "-c" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout='gpiochip0 - 54 lines:\n\tline  19:\t"GPIO19"\toutput consumer="nodered"\n',
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="invalid")

    monkeypatch.setattr(subprocess, "run", fake_gpioinfo)
    assert 'consumer="nodered"' in btn_mod._inspect_gpio_consumer("gpiochip0", 19)

    # Buzzer libgpiod v2 busy error must NOT be masked by v1 syntax error
    monkeypatch.setattr(buz_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("gpioset", "gpioinfo") else None)
    monkeypatch.setattr(buz_mod, "_detect_gpioset_version", lambda _bin: "v2")

    def fake_buz_run(cmd, **kw):
        if cmd[0].endswith("gpioinfo") and "-c" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='\tline  19:\t"GPIO19"\toutput consumer="nodered"\n', stderr="")
        if "-c" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="gpioset: unable to request lines: Device or resource busy")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="gpioset: invalid option")

    monkeypatch.setattr(subprocess, "run", fake_buz_run)
    buz = buz_mod.BuzzerController(mock=False)
    buz.active_chip = "gpiochip0"
    with pytest.raises(RuntimeError, match="Device or resource busy"):
        buz._set_gpio_sync(True)


def test_oled_wifi_ap_page_and_password_visibility(authed_client: TestClient) -> None:
    """Verify dedicated wifi_ap page, live AP metadata, show/hide password toggle, and non-WiFi carousel auto-skip."""
    import copy

    st0 = authed_client.get("/api/oled/status").json()
    page_ids = [p["id"] for p in st0["config"]["display"]["pages"]]
    assert "wifi_ap" in page_ids
    assert page_ids.index("wifi_ap") < page_ids.index("qr_code")
    assert st0["config"]["qr_code"]["show_wifi_password"] is True
    assert st0["live_wifi_ap"]["active"] is True
    assert st0["live_wifi_ap"]["ssid"] == "iriv"
    assert st0["live_wifi_ap"]["password"] == "iriv1234"

    # Jump to dedicated wifi_ap page -> renders valid QR + credentials PNG
    go_ap = authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "wifi_ap"})
    assert go_ap.status_code == 200
    assert go_ap.json()["ok"] is True
    png_ap_clear = authed_client.get("/api/oled/preview.png").content
    assert png_ap_clear[:8] == b"\x89PNG\r\n\x1a\n"

    # Toggle show_wifi_password -> False changes rendered image (masks password)
    cfg = copy.deepcopy(st0["config"])
    cfg["qr_code"]["show_wifi_password"] = False
    upd = authed_client.put("/api/oled/config", json={"qr_code": cfg["qr_code"]})
    assert upd.status_code == 200
    authed_client.post("/api/oled/control", json={"action": "goto_page", "page_id": "wifi_ap"})
    png_ap_masked = authed_client.get("/api/oled/preview.png").content
    assert png_ap_masked[:8] == b"\x89PNG\r\n\x1a\n"
    assert png_ap_masked != png_ap_clear

    # On non-WiFi board, carousel auto-skips wifi_ap cleanly
    container = authed_client.app.state.container
    container.board_network._mock_wifi_available = False
    try:
        enabled = container.oled._enabled_pages(container.oled.get_config())
        assert "wifi_ap" not in enabled
    finally:
        container.board_network._mock_wifi_available = True


def test_oled_wifi_ap_long_ssid_and_live_nm_reader(monkeypatch) -> None:
    """Verify long stock SSID (iriv-a99740e25be10a2b) renders crisp integer-scaled QR and live NM reader parses Hotspot."""
    import subprocess
    from app.modules.oled.oled_renderer import OledRenderer
    from app.modules.oled import oled_service as svc_mod

    renderer = OledRenderer()
    ctx = {
        "wifi_available": True,
        "wifi": {"mode": "ap", "ap_ssid": "iriv", "ap_password": "iriv1234", "ap_dhcp": {"gateway_ip": "10.42.0.1"}},
        "live_wifi_ap": {
            "active": True,
            "ssid": "iriv-a99740e25be10a2b",
            "password": "iriv1234",
            "ip": "10.42.0.1",
            "source": "live_nm",
        },
        "webui_ips": {"wlan0": "10.42.0.1", "eth0": "10.10.10.57"},
        "port": 8080,
    }
    img_ap = renderer.render_wifi_ap(128, 64, {"show_wifi_password": True}, ctx)
    assert img_ap.size == (128, 64)
    img_web = renderer.render_qr(128, 64, {"source": "webui", "webui_interface": "auto", "label": "Web UI", "show_wifi_password": True}, ctx)
    assert img_web.size == (128, 64)

    # Test _read_live_nm_wifi_ap_sync parses active Hotspot-2
    monkeypatch.setattr(svc_mod.shutil, "which", lambda name: "/usr/bin/nmcli" if name == "nmcli" else None)

    def fake_nm(cmd, **kw):
        if "--active" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="Hotspot-2:802-11-wireless:wlan0\nWired connection 1:802-3-ethernet:eth0\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="ap\niriv-a99740e25be10a2b\niriv1234\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_nm)
    live = svc_mod.OledService._read_live_nm_wifi_ap_sync("wlan0")
    assert live is not None
    assert live["active"] is True
    assert live["ssid"] == "iriv-a99740e25be10a2b"
    assert live["password"] == "iriv1234"

