"""Tests for IRIV Manager System Overview, Multi-Board Detection, and Node-RED Flow Analysis."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import Database
from app.modules.system import system_service as system_service_mod
from app.modules.system.nodered_service import NodeRedServiceManager
from app.modules.system.system_service import SystemService


def _write_file(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def test_health_and_system_overview(authed_client: TestClient) -> None:
    health = authed_client.get("/api/health").json()
    assert health["app"] == "IRIV Manager"
    assert health["status"] == "ok"

    overview = authed_client.get("/api/system/overview").json()
    assert overview["app"] == "IRIV Manager"
    assert overview["mode"] == "mock"

    sys_info = overview["system"]
    assert sys_info["board_family"] == "edgeai"
    assert sys_info["som_model"] == "CM5"
    assert sys_info["board_sku"] == "IRIV EdgeAI CM5"
    assert "IRIV EdgeAI CM5" in sys_info["board_model"]
    assert sys_info["capabilities"] == {
        "has_wifi": True,
        "has_ai_hat_slot": True,
        "has_rtc_pcf85063": False,
        "has_adc_ads1115": False,
        "has_rs232": False,
        "has_pwm_lighting": True,
        "has_minipcie_reset_gpio5": True,
    }
    assert sys_info["cpu_cores"] >= 1
    assert sys_info["memory_total_mb"] > 0
    assert sys_info["disk_total_gb"] > 0
    assert sys_info["serial_number"] != ""
    assert sys_info["ai_hat"]["detected"] is True
    assert "Hailo" in sys_info["ai_hat"]["model"]

    nr = overview["nodered_service"]
    assert nr["installed"] is True
    assert "oled_conflict" in nr
    assert "wifi_conflict" in nr
    assert nr["has_custom_flows"] is False
    assert nr["custom_tabs"] == []
    assert nr["custom_node_count"] == 0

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
    assert st0["has_custom_flows"] is False
    assert st0["custom_tabs"] == []
    assert st0["custom_node_count"] == 0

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

    ov1 = authed_client.get("/api/system/overview").json()
    assert ov1["nodered_service"]["wifi_conflict"] is False
    assert ov1["nodered_service"]["oled_conflict"] is False

    net_after = authed_client.get("/api/cellular/network").json()
    assert net_after["nodered_hotspot"]["nodered_service_active"] is False
    assert net_after["nodered_hotspot"]["active_conflict"] is False

    # Re-enable Node-RED service (with OLED auto-takeover active, no OLED conflict should arise)
    res_en = authed_client.post("/api/system/nodered/enable")
    assert res_en.status_code == 200
    assert res_en.json()["ok"] is True
    assert res_en.json()["data"]["status"]["active"] is True
    assert res_en.json()["data"]["status"]["enabled"] is True

    st2 = authed_client.get("/api/system/nodered").json()
    assert st2["oled_conflict"] is False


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


def test_offline_modem_fast_fails_immediately(tmp_path: Path) -> None:
    import time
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


def test_board_detection_picontrol_cm4_and_non_wifi(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("IRIVM_BOARD_MODEL", raising=False)
    monkeypatch.delenv("PICM_BOARD_MODEL", raising=False)

    proc_root = tmp_path / "proc"
    sys_root = tmp_path / "sys"
    dev_root = tmp_path / "dev"
    _write_file(proc_root / "device-tree" / "model", b"Raspberry Pi Compute Module 4 Rev 1.1\x00")
    # Intentionally no wlan0 or ieee80211/phy* -> non-WiFi CM4 Lite

    # Verify hailortcli is never called on picontrol
    called = False

    def _fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("hailortcli must be skipped on PiControl")

    monkeypatch.setattr(system_service_mod.subprocess, "run", _fail_if_called)

    svc = SystemService(mode="hardware", sys_root=sys_root, proc_root=proc_root, dev_root=dev_root)
    info = svc.get_system_info()
    assert info["board_family"] == "picontrol"
    assert info["som_model"] == "CM4"
    assert info["board_sku"] == "IRIV PiControl CM4"
    assert "IRIV PiControl CM4" in info["board_model"]
    assert "Compute Module 4" in info["board_model"]
    assert info["capabilities"] == {
        "has_wifi": False,
        "has_ai_hat_slot": False,
        "has_rtc_pcf85063": True,
        "has_adc_ads1115": True,
        "has_rs232": True,
        "has_pwm_lighting": False,
        "has_minipcie_reset_gpio5": False,
    }
    assert info["ai_hat"]["detected"] is False
    assert called is False


def test_board_detection_picontrol_cm5_via_rtc_and_ads1115(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("IRIVM_BOARD_MODEL", raising=False)
    monkeypatch.delenv("PICM_BOARD_MODEL", raising=False)

    # Case 1: CM5 + PCF85063 RTC + Wi-Fi via ieee80211/phy0
    proc1 = tmp_path / "case1" / "proc"
    sys1 = tmp_path / "case1" / "sys"
    _write_file(proc1 / "device-tree" / "model", b"Raspberry Pi Compute Module 5 Rev 1.0\x00")
    _write_file(sys1 / "class" / "rtc" / "rtc0" / "name", "rtc-pcf85063 10-0051\n")
    (sys1 / "class" / "ieee80211" / "phy0").mkdir(parents=True, exist_ok=True)

    svc1 = SystemService(mode="hardware", sys_root=sys1, proc_root=proc1, dev_root=tmp_path / "case1" / "dev")
    prof1 = svc1.get_board_profile()
    assert prof1["board_family"] == "picontrol"
    assert prof1["som_model"] == "CM5"
    assert prof1["board_sku"] == "IRIV PiControl CM5"
    assert prof1["capabilities"]["has_wifi"] is True
    assert prof1["capabilities"]["has_rtc_pcf85063"] is True
    assert prof1["capabilities"]["has_adc_ads1115"] is True
    assert prof1["capabilities"]["has_rs232"] is True
    assert prof1["capabilities"]["has_ai_hat_slot"] is False

    # Case 2: CM5 + ADS1115 at /sys/bus/i2c/devices/1-0048 (no RTC sysfs, no Wi-Fi)
    proc2 = tmp_path / "case2" / "proc"
    sys2 = tmp_path / "case2" / "sys"
    _write_file(proc2 / "device-tree" / "compatible", b"raspberrypi,5-compute-module\x00brcm,bcm2712\x00")
    (sys2 / "bus" / "i2c" / "devices" / "1-0048").mkdir(parents=True, exist_ok=True)

    svc2 = SystemService(mode="hardware", sys_root=sys2, proc_root=proc2, dev_root=tmp_path / "case2" / "dev")
    prof2 = svc2.get_board_profile()
    assert prof2["board_family"] == "picontrol"
    assert prof2["som_model"] == "CM5"
    assert prof2["board_sku"] == "IRIV PiControl CM5"
    assert prof2["capabilities"]["has_wifi"] is False


def test_board_detection_edgeai_cm5_via_pcie_and_usb3_eth1(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("IRIVM_BOARD_MODEL", raising=False)
    monkeypatch.delenv("PICM_BOARD_MODEL", raising=False)

    # Case 1: CM5 + ASMedia PCIe switch (0x1b21) + Hailo (0x1e60) + wlan0
    proc1 = tmp_path / "edge1" / "proc"
    sys1 = tmp_path / "edge1" / "sys"
    _write_file(proc1 / "device-tree" / "model", b"Raspberry Pi Compute Module 5 Rev 1.0\x00")
    _write_file(sys1 / "bus" / "pci" / "devices" / "pci_0000_01_00.0" / "vendor", "0x1b21\n")
    _write_file(sys1 / "bus" / "pci" / "devices" / "pci_0000_03_00.0" / "vendor", "0x1e60\n")
    (sys1 / "class" / "net" / "wlan0").mkdir(parents=True, exist_ok=True)

    svc1 = SystemService(mode="hardware", sys_root=sys1, proc_root=proc1, dev_root=tmp_path / "edge1" / "dev")
    prof1 = svc1.get_board_profile()
    assert prof1["board_family"] == "edgeai"
    assert prof1["som_model"] == "CM5"
    assert prof1["board_sku"] == "IRIV EdgeAI CM5"
    assert "IRIV PiControl" not in prof1["board_model"]
    assert "IRIV EdgeAI CM5" in prof1["board_model"]
    assert prof1["capabilities"] == {
        "has_wifi": True,
        "has_ai_hat_slot": True,
        "has_rtc_pcf85063": False,
        "has_adc_ads1115": False,
        "has_rs232": False,
        "has_pwm_lighting": True,
        "has_minipcie_reset_gpio5": True,
    }

    # Case 2: CM5 + eth1 r8152 USB3 GbE without PiControl cues (and no Hailo installed yet)
    proc2 = tmp_path / "edge2" / "proc"
    sys2 = tmp_path / "edge2" / "sys"
    _write_file(proc2 / "device-tree" / "model", b"Raspberry Pi Compute Module 5 Rev 1.0\x00")
    _write_file(sys2 / "class" / "net" / "eth1" / "device" / "uevent", "DRIVER=r8152\n")

    svc2 = SystemService(mode="hardware", sys_root=sys2, proc_root=proc2, dev_root=tmp_path / "edge2" / "dev")
    prof2 = svc2.get_board_profile()
    assert prof2["board_family"] == "edgeai"
    assert prof2["board_sku"] == "IRIV EdgeAI CM5"
    assert prof2["capabilities"]["has_wifi"] is False

    # Case 3: CM5 + eth1 USB3 SuperSpeed (speed == 5000) without PiControl cues
    proc3 = tmp_path / "edge3" / "proc"
    sys3 = tmp_path / "edge3" / "sys"
    _write_file(proc3 / "device-tree" / "model", b"Raspberry Pi Compute Module 5 Rev 1.0\x00")
    _write_file(sys3 / "class" / "net" / "eth1" / "device" / "speed", "5000\n")

    svc3 = SystemService(mode="hardware", sys_root=sys3, proc_root=proc3, dev_root=tmp_path / "edge3" / "dev")
    prof3 = svc3.get_board_profile()
    assert prof3["board_family"] == "edgeai"
    assert prof3["board_sku"] == "IRIV EdgeAI CM5"


def test_board_detection_env_override(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("IRIVM_BOARD_MODEL", "picontrol_cm5")
    svc = SystemService(mode="hardware", sys_root=tmp_path / "sys", proc_root=tmp_path / "proc")
    prof = svc.get_board_profile()
    assert prof["board_family"] == "picontrol"
    assert prof["som_model"] == "CM5"
    assert prof["board_sku"] == "IRIV PiControl CM5"


def test_cpu_thermal_zone_preference_and_cpu_percent_dt_zero_cache(tmp_path: Path) -> None:
    sys_root = tmp_path / "sys"
    proc_root = tmp_path / "proc"

    # thermal_zone0 is nvme (37.5C), thermal_zone1 is cpu-thermal (54.2C)
    _write_file(sys_root / "class" / "thermal" / "thermal_zone0" / "type", "nvme-thermal\n")
    _write_file(sys_root / "class" / "thermal" / "thermal_zone0" / "temp", "37500\n")
    _write_file(sys_root / "class" / "thermal" / "thermal_zone1" / "type", "cpu-thermal\n")
    _write_file(sys_root / "class" / "thermal" / "thermal_zone1" / "temp", "54200\n")

    svc = SystemService(mode="hardware", sys_root=sys_root, proc_root=proc_root)
    assert svc._read_temperature_c() == 54.2

    # Fallback to thermal_zone0 when cpu-thermal is absent
    sys_fb = tmp_path / "sys_fb"
    _write_file(sys_fb / "class" / "thermal" / "thermal_zone0" / "type", "soc-other\n")
    _write_file(sys_fb / "class" / "thermal" / "thermal_zone0" / "temp", "43100\n")
    svc_fb = SystemService(mode="hardware", sys_root=sys_fb, proc_root=proc_root)
    assert svc_fb._read_temperature_c() == 43.1

    # CPU percent caches last computed value when dt == 0
    stat_file = proc_root / "stat"
    _write_file(stat_file, "cpu  100 0 100 800 0 0 0 0 0 0\n")
    _ = svc._read_cpu_percent()  # initial seed
    # Delta: total +100 (user +30, system +10, idle +60) => 40.0%
    _write_file(stat_file, "cpu  130 0 110 860 0 0 0 0 0 0\n")
    assert svc._read_cpu_percent() == 40.0
    # Back-to-back call with identical /proc/stat (dt == 0) must keep 40.0, not dip to 0.0
    assert svc._read_cpu_percent() == 40.0


def test_ai_hat_pcie_fallback_and_transient_busy_recovery(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("IRIVM_BOARD_MODEL", raising=False)
    proc_root = tmp_path / "proc"
    sys_root = tmp_path / "sys"
    dev_root = tmp_path / "dev"
    _write_file(proc_root / "device-tree" / "model", b"Raspberry Pi Compute Module 5 Rev 1.0\x00")
    _write_file(sys_root / "bus" / "pci" / "devices" / "pci_0000_03_00.0" / "vendor", "0x1e60\n")

    svc = SystemService(mode="hardware", sys_root=sys_root, proc_root=proc_root, dev_root=dev_root)
    monkeypatch.setattr(system_service_mod.shutil, "which", lambda name: "/usr/bin/hailortcli")

    # First call: hailortcli fails (HAILO_DEVICE_IN_USE) -> falls back to PCIe presence without caching False
    monkeypatch.setattr(
        system_service_mod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, "", "HAILO_DEVICE_IN_USE"),
    )
    first = svc._detect_ai_hat("edgeai")
    assert first["detected"] is True
    assert svc._ai_hat_cache is None

    # Second call: hailortcli succeeds (including NUL bytes) -> returns enriched model and caches it
    stdout_with_nul = (
        "Firmware Version: 4.20.0 (release)\x00\n"
        "Device Architecture: HAILO8L\x00\n"
        "Board Name: Hailo-8\x00\n"
    )
    monkeypatch.setattr(
        system_service_mod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout_with_nul, ""),
    )
    second = svc._detect_ai_hat("edgeai")
    assert second == {
        "detected": True,
        "architecture": "HAILO8L",
        "model": "Hailo-8L (13 TOPS)",
        "firmware": "4.20.0",
        "board_name": "Hailo-8",
    }
    assert svc._ai_hat_cache == second

    # Also verify /dev/hailo0 fallback when hailortcli is not installed
    dev_fb = tmp_path / "dev_fb"
    _write_file(dev_fb / "hailo0", b"")
    svc_dev = SystemService(mode="hardware", sys_root=tmp_path / "sys_empty", proc_root=proc_root, dev_root=dev_fb)
    monkeypatch.setattr(system_service_mod.shutil, "which", lambda name: None)
    dev_res = svc_dev._detect_ai_hat("edgeai")
    assert dev_res["detected"] is True
    assert svc_dev._ai_hat_cache is None


def test_nodered_analyze_flows_stock_vs_custom(tmp_path: Path) -> None:
    db = Database(tmp_path / "nr_analyze.db")
    db.init_schema()
    try:
        # 1. Stock Cytron flows only (MISC, OLED, Dashboard, GPIO + Hailo MQTT)
        stock_file = tmp_path / "stock" / "flows.json"
        stock_flows = [
            {"id": "t1", "type": "tab", "label": "MISC"},
            {"id": "t2", "type": "tab", "label": "OLED"},
            {"id": "t3", "type": "tab", "label": "Dashboard"},
            {"id": "t4", "type": "tab", "label": "GPIO"},
            {"id": "t5", "type": "tab", "label": "Disabled Draft", "disabled": True},
            {"id": "n1", "type": "oled-config", "name": "OLED"},
            {"id": "n2", "type": "String", "z": "t2", "name": "Draw IP"},
            {"id": "n3", "type": "rpi-gpio in", "z": "t4", "pin": "7"},
            {"id": "n4", "type": "mqtt in", "z": "t3", "topic": "hailo/detections"},
            {"id": "n5", "type": "modbus-read", "z": "t5", "name": "Disabled Tab Modbus"},
            {"id": "n6", "type": "modbus-read", "z": "t4", "name": "Disabled Node", "d": True},
        ]
        _write_file(stock_file, json.dumps(stock_flows))

        mgr_stock = NodeRedServiceManager(db=db, mode="hardware", nodered_search_globs=[str(stock_file)])
        res_stock = mgr_stock.analyze_flows_sync()
        assert res_stock == {
            "has_custom_flows": False,
            "custom_tabs": [],
            "custom_node_count": 0,
        }

        # 2. Custom PiControl tab (Modbus PLC + ADS1115) plus custom MQTT node on stock tab
        custom_file_1 = tmp_path / "custom" / "flows.json"
        custom_file_2 = tmp_path / "custom" / "flows_iriv.json"
        flows_1 = [
            {"id": "t1", "type": "tab", "label": "OLED"},
            {"id": "t-plc", "type": "tab", "label": "Modbus PLC"},
            {"id": "n1", "type": "modbus-read", "z": "t-plc", "name": "Read Tank"},
            {"id": "n2", "type": "ads1115", "z": "t-plc", "name": "Analog AI0"},
            {"id": "n3", "type": "comment", "z": "t-plc", "name": "Docs Only"},
        ]
        flows_2 = [
            {"id": "t-gpio", "type": "tab", "label": "GPIO"},
            {"id": "n4", "type": "mqtt out", "z": "t-gpio", "topic": "factory/line1/alarm"},
        ]
        _write_file(custom_file_1, json.dumps(flows_1))
        _write_file(custom_file_2, json.dumps(flows_2))

        mgr_custom = NodeRedServiceManager(
            db=db,
            mode="hardware",
            nodered_search_globs=[str(tmp_path / "custom" / "flows*.json")],
        )
        res_custom = mgr_custom.analyze_flows_sync()
        assert res_custom["has_custom_flows"] is True
        assert res_custom["custom_tabs"] == ["Modbus PLC"]
        assert res_custom["custom_node_count"] == 3
    finally:
        db.close()
