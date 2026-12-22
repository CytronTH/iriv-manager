"""SQLite persistence layer for users, APN profiles, settings, and event logs."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.security import hash_password

DEFAULT_PRESETS: list[dict[str, Any]] = [
    {
        "name": "AIS Internet",
        "carrier": "AIS",
        "apn": "internet",
        "pdp_type": "IP",
        "auth_type": "NONE",
        "username": "",
        "password": "",
        "static_pdp_ip": "",
        "network_mode": "AUTO",
        "roaming_enabled": 0,
        "is_preset": 1,
        "is_active": 1,
    },
    {
        "name": "TrueMove H Internet",
        "carrier": "TrueMove H",
        "apn": "internet",
        "pdp_type": "IP",
        "auth_type": "PAP",
        "username": "true",
        "password": "true",
        "static_pdp_ip": "",
        "network_mode": "AUTO",
        "roaming_enabled": 0,
        "is_preset": 1,
        "is_active": 0,
    },
    {
        "name": "dtac Internet",
        "carrier": "dtac",
        "apn": "www.dtac.co.th",
        "pdp_type": "IP",
        "auth_type": "NONE",
        "username": "",
        "password": "",
        "static_pdp_ip": "",
        "network_mode": "AUTO",
        "roaming_enabled": 0,
        "is_preset": 1,
        "is_active": 0,
    },
    {
        "name": "NT / TOT / CAT Mobile",
        "carrier": "NT",
        "apn": "internet",
        "pdp_type": "IP",
        "auth_type": "NONE",
        "username": "",
        "password": "",
        "static_pdp_ip": "",
        "network_mode": "AUTO",
        "roaming_enabled": 0,
        "is_preset": 1,
        "is_active": 0,
    },
    {
        "name": "Private APN / Fixed IP (Template)",
        "carrier": "Custom Fixed IP",
        "apn": "private.apn.example",
        "pdp_type": "IP",
        "auth_type": "PAP",
        "username": "fixedip_user",
        "password": "",
        "static_pdp_ip": "",
        "network_mode": "LTE",
        "roaming_enabled": 0,
        "is_preset": 1,
        "is_active": 0,
    },
]

DEFAULT_WATCHDOG_CONFIG: dict[str, Any] = {
    "enabled": True,
    "interval_seconds": 30,
    "ping_targets": ["8.8.8.8", "1.1.1.1"],
    "ping_timeout_seconds": 4,
    "fail_threshold": 3,
    "enable_interface_bounce": True,
    "enable_soft_reset": True,
    "enable_hard_reset": True,
    "hard_reset_cooldown_seconds": 300,
}

DEFAULT_NETWORK_CONFIG: dict[str, Any] = {
    "cellular_interface": "usb0",
    "ip_mode": "dhcp",  # "dhcp" | "static"
    "static_ip": "",
    "prefix_length": 24,
    "gateway": "",
    "dns_primary": "8.8.8.8",
    "dns_secondary": "1.1.1.1",
    "routing_mode": "eth_primary",  # "eth_primary" | "cellular_primary" | "custom"
    "eth_interface": "eth0",
    "eth_metric": 100,
    "cellular_metric": 400,
}

DEFAULT_BOARD_NETWORK_CONFIG: dict[str, Any] = {
    "wan_priority": [
        {"interface": "eth0", "enabled": True, "custom_metric": 100},
        {"interface": "eth1", "enabled": True, "custom_metric": 200},
        {"interface": "wlan0", "enabled": False, "custom_metric": 300},
        {"interface": "cellular", "enabled": True, "custom_metric": 400},
    ],
    "use_custom_metrics": False,
    "static_routes": [],
    "interfaces": {
        "eth0": {
            "mode": "dhcp_client",  # "dhcp_client" | "static" | "router"
            "static_ip": "",
            "prefix_length": 24,
            "gateway": "",
            "dns_servers": ["8.8.8.8", "1.1.1.1"],
            "dhcp": {
                "gateway_ip": "192.168.10.1",
                "prefix_length": 24,
                "range_start": "192.168.10.100",
                "range_end": "192.168.10.200",
                "lease_time": "12h",
                "dns_servers": ["8.8.8.8", "1.1.1.1"],
                "internet_mode": "isolated",  # "isolated" | "auto_wan" | "pin_wan"
                "pinned_wan": "",
                "reservations": [],
            },
        },
        "eth1": {
            "mode": "dhcp_client",
            "static_ip": "",
            "prefix_length": 24,
            "gateway": "",
            "dns_servers": ["8.8.8.8", "1.1.1.1"],
            "dhcp": {
                "gateway_ip": "192.168.20.1",
                "prefix_length": 24,
                "range_start": "192.168.20.100",
                "range_end": "192.168.20.200",
                "lease_time": "12h",
                "dns_servers": ["8.8.8.8", "1.1.1.1"],
                "internet_mode": "isolated",
                "pinned_wan": "",
                "reservations": [],
            },
        },
    },
    "wifi": {
        "interface": "wlan0",
        "mode": "ap",  # "ap" | "client" | "disabled"
        "ap_ssid": "iriv",
        "ap_password": "iriv1234",
        "ap_band": "bg",  # "bg" (2.4GHz) | "a" (5GHz)
        "ap_channel": 6,
        "ap_dhcp": {
            "gateway_ip": "10.42.0.1",
            "prefix_length": 24,
            "range_start": "10.42.0.10",
            "range_end": "10.42.0.100",
            "lease_time": "12h",
            "dns_servers": ["8.8.8.8", "1.1.1.1"],
            "internet_mode": "isolated",
            "pinned_wan": "",
            "reservations": [],
        },
        "client_ssid": "",
        "client_password": "",
    },
    "nodered_takeover": {
        "taken_over": False,
        "flows_path": "",
        "backup_path": "",
        "disabled_node_ids": [],
        "taken_over_at": None,
    },
}

DEFAULT_OLED_CONFIG: dict[str, Any] = {
    "enabled": True,
    "power_on": True,
    "hardware": {
        "i2c_bus": 1,
        "i2c_address": "0x3c",
        "driver": "ssd1306",  # "ssd1306" | "sh1106"
        "width": 128,
        "height": 64,  # 64 | 32
        "rotation": 0,  # 0 | 180
    },
    "display": {
        "contrast": 200,
        "invert": False,
        "preview_theme": "yellow_blue",  # "cyan" | "white" | "yellow_blue"
        "dim_after_seconds": 60,
        "dim_contrast": 20,
        "sleep_after_seconds": 300,
        "pixel_shift": True,
        "splash_enabled": True,
        "splash_seconds": 4,
        "cycle_seconds": 5,
        "pages": [
            {"id": "system", "enabled": True},
            {"id": "network", "enabled": True},
            {"id": "cellular", "enabled": True},
            {"id": "remote", "enabled": True},
            {"id": "custom_text", "enabled": False},
            {"id": "wifi_ap", "enabled": True},
            {"id": "qr_code", "enabled": True},
            {"id": "logo", "enabled": False},
        ],
    },
    "custom_text": {
        "title": "Cytron IRIV",
        "lines": ["Site: Factory-01", "IRIV Manager Ready", ""],
    },
    "qr_code": {
        "source": "webui",  # "webui" | "wifi_ap" | "remote" | "custom"
        "webui_interface": "auto",  # "auto" (wlan0 -> eth0 -> eth1 -> cellular) | "wlan0" | "eth0" | "eth1" | "cellular"
        "custom_content": "",
        "label": "Web UI",
        "show_wifi_password": True,
    },
    "logo": {
        "has_custom_logo": False,
        "threshold": 128,
        "dither": False,
        "invert": False,
        "image_b64": "",
    },
    "button": {
        "enabled": True,
        "gpio_chip": "auto",
        "gpio_pin": 4,
        "active_low": True,
        "long_press_ms": 1500,
        "short_press_action": "next_page",  # "next_page" | "wake_only"
        "long_press_action": "toggle_power",  # "toggle_power" | "show_qr" | "show_network"
        "shutdown_hold_enabled": True,
        "shutdown_hold_ms": 5000,
    },
    "buzzer": {
        "enabled": True,
        "gpio_chip": "auto",
        "gpio_pin": 19,
        "active_high": True,
        "beep_on_button": True,
        "button_short_ms": 60,
        "button_long_ms": 160,
        "mute": False,
    },
    "push_api": {
        "enabled": True,
        "api_key": "",
        "allow_localhost_no_key": False,
        "default_ttl_seconds": 15,
    },
    "nodered_takeover": {
        "auto_takeover": True,
        "released_to_nodered": False,
        "taken_over": False,
        "flows_path": "",
        "backup_path": "",
        "disabled_node_ids": [],
        "taken_over_at": None,
    },
}

DEFAULT_UPDATER_CONFIG: dict[str, Any] = {
    "enabled": True,
    "check_interval_hours": 6,
    "auto_install": False,
    "maintenance_window": "03:00",
    "channel": "release",  # "release" | "branch"
    "branch": "main",
    "github_repo": "CytronTH/iriv-manager",
}

DEFAULT_SMS_REMOTE_CONFIG: dict[str, Any] = {
    "enabled": False,
    "whitelist": [],
    "pin": "",
    "allow_status": True,
    "allow_reboot": True,
    "allow_4g_reset": True,
    "allow_tunnel": True,
    "poll_interval_seconds": 20,
}

DEFAULT_TELEMETRY_CONFIG: dict[str, Any] = {
    "enabled": True,
    "sample_interval_seconds": 60,
    "quota_enabled": False,
    "quota_gb": 20.0,
    "reset_day": 1,
    "warn_percent": 80,
    "crit_percent": 95,
}

DEFAULT_SERVICES_CONFIG: dict[str, Any] = {
    "pinned_units": [],
}


DEFAULT_ALARM_RULES: list[dict[str, Any]] = [
    {
        "name": "High SoC Temperature",
        "enabled": 0,
        "metric": "temperature_c",
        "operator": ">=",
        "threshold": 75.0,
        "duration_seconds": 10,
        "cooldown_seconds": 120,
        "severity": "critical",
        "oled_title": "TEMP HIGH",
        "oled_message": "SoC Temp: {value} C\nCheck Cooling",
        "show_on_oled": 1,
        "oled_ttl_seconds": 0,
        "buzzer_pattern": "alarm",
        "buzzer_repeat_interval": 15,
    },
    {
        "name": "High CPU Usage",
        "enabled": 0,
        "metric": "cpu_percent",
        "operator": ">=",
        "threshold": 90.0,
        "duration_seconds": 30,
        "cooldown_seconds": 120,
        "severity": "warning",
        "oled_title": "CPU HIGH",
        "oled_message": "CPU Load: {value}%\nLimit: {threshold}%",
        "show_on_oled": 1,
        "oled_ttl_seconds": 30,
        "buzzer_pattern": "double",
        "buzzer_repeat_interval": 0,
    },
    {
        "name": "High Memory Usage",
        "enabled": 0,
        "metric": "memory_percent",
        "operator": ">=",
        "threshold": 90.0,
        "duration_seconds": 30,
        "cooldown_seconds": 120,
        "severity": "warning",
        "oled_title": "RAM HIGH",
        "oled_message": "Memory: {value}%\nLimit: {threshold}%",
        "show_on_oled": 1,
        "oled_ttl_seconds": 30,
        "buzzer_pattern": "double",
        "buzzer_repeat_interval": 0,
    },
    {
        "name": "Low Disk Space",
        "enabled": 0,
        "metric": "disk_percent",
        "operator": ">=",
        "threshold": 90.0,
        "duration_seconds": 30,
        "cooldown_seconds": 300,
        "severity": "warning",
        "oled_title": "DISK FULL",
        "oled_message": "Disk Used: {value}%\nClean Storage",
        "show_on_oled": 1,
        "oled_ttl_seconds": 30,
        "buzzer_pattern": "triple",
        "buzzer_repeat_interval": 0,
    },
    {
        "name": "4G Cellular Disconnected",
        "enabled": 0,
        "metric": "cellular_connected",
        "operator": "==",
        "threshold": 0.0,
        "duration_seconds": 60,
        "cooldown_seconds": 180,
        "severity": "critical",
        "oled_title": "4G OFFLINE",
        "oled_message": "Cellular Link Down\nCheck SIM / Antenna",
        "show_on_oled": 1,
        "oled_ttl_seconds": 0,
        "buzzer_pattern": "alarm",
        "buzzer_repeat_interval": 30,
    },
    {
        "name": "Weak 4G Signal (RSRP)",
        "enabled": 0,
        "metric": "cellular_rsrp",
        "operator": "<=",
        "threshold": -115.0,
        "duration_seconds": 30,
        "cooldown_seconds": 180,
        "severity": "warning",
        "oled_title": "4G WEAK SIG",
        "oled_message": "RSRP: {value} dBm\nCheck Antenna",
        "show_on_oled": 1,
        "oled_ttl_seconds": 20,
        "buzzer_pattern": "double",
        "buzzer_repeat_interval": 0,
    },
    {
        "name": "Watchdog Ping Failures",
        "enabled": 0,
        "metric": "watchdog_failures",
        "operator": ">=",
        "threshold": 3.0,
        "duration_seconds": 5,
        "cooldown_seconds": 180,
        "severity": "critical",
        "oled_title": "NET WATCHDOG",
        "oled_message": "Ping Fails: {value}\nAuto-Recovering",
        "show_on_oled": 1,
        "oled_ttl_seconds": 0,
        "buzzer_pattern": "alarm",
        "buzzer_repeat_interval": 20,
    },
    {
        "name": "Ethernet eth0 Disconnected",
        "enabled": 0,
        "metric": "eth0_up",
        "operator": "==",
        "threshold": 0.0,
        "duration_seconds": 15,
        "cooldown_seconds": 120,
        "severity": "warning",
        "oled_title": "ETH0 DOWN",
        "oled_message": "LAN Port eth0 Down\nCheck Cable",
        "show_on_oled": 1,
        "oled_ttl_seconds": 0,
        "buzzer_pattern": "double",
        "buzzer_repeat_interval": 0,
    },
    {
        "name": "SIM Monthly Data Quota Warning",
        "enabled": 0,
        "metric": "sim_data_used_percent",
        "operator": ">=",
        "threshold": 85.0,
        "duration_seconds": 10,
        "cooldown_seconds": 3600,
        "severity": "warning",
        "oled_title": "SIM QUOTA",
        "oled_message": "Data Used: {value}%\nLimit: {threshold}%",
        "show_on_oled": 1,
        "oled_ttl_seconds": 30,
        "buzzer_pattern": "double",
        "buzzer_repeat_interval": 0,
    },
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite database wrapper."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def init_schema(
        self,
        default_admin_user: str = "admin",
        default_admin_password: str = "irivadmin",
        serial_port: str = "auto",
        serial_baudrate: int = 115200,
        gpio_chip: str = "auto",
        gpio_pin: int = 6,
        gpio_pulse_seconds: float = 3.0,
    ) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    must_change_password INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS apn_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    carrier TEXT NOT NULL DEFAULT '',
                    apn TEXT NOT NULL,
                    pdp_type TEXT NOT NULL DEFAULT 'IP',
                    auth_type TEXT NOT NULL DEFAULT 'NONE',
                    username TEXT NOT NULL DEFAULT '',
                    password TEXT NOT NULL DEFAULT '',
                    static_pdp_ip TEXT NOT NULL DEFAULT '',
                    network_mode TEXT NOT NULL DEFAULT 'AUTO',
                    roaming_enabled INTEGER NOT NULL DEFAULT 0,
                    is_preset INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS event_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS alarm_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    metric TEXT NOT NULL,
                    operator TEXT NOT NULL DEFAULT '>=',
                    threshold REAL NOT NULL DEFAULT 0.0,
                    duration_seconds INTEGER NOT NULL DEFAULT 10,
                    cooldown_seconds INTEGER NOT NULL DEFAULT 120,
                    severity TEXT NOT NULL DEFAULT 'warning',
                    oled_title TEXT NOT NULL DEFAULT 'ALARM',
                    oled_message TEXT NOT NULL DEFAULT '',
                    show_on_oled INTEGER NOT NULL DEFAULT 1,
                    oled_ttl_seconds INTEGER NOT NULL DEFAULT 0,
                    buzzer_pattern TEXT NOT NULL DEFAULT 'alarm',
                    buzzer_repeat_interval INTEGER NOT NULL DEFAULT 0,
                    notify_channel_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notification_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    channel_type TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    events_json TEXT NOT NULL DEFAULT '["alarm","watchdog"]',
                    min_severity TEXT NOT NULL DEFAULT 'warning',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notification_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    channel_name TEXT NOT NULL DEFAULT '',
                    channel_type TEXT NOT NULL DEFAULT '',
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'warning',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 10,
                    next_retry_at TEXT,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    sent_at TEXT
                );

                CREATE TABLE IF NOT EXISTS sms_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ok',
                    command_executed TEXT NOT NULL DEFAULT '',
                    modem_index INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS telemetry_samples (
                    resolution TEXT NOT NULL,
                    ts_epoch INTEGER NOT NULL,
                    cpu_pct REAL,
                    mem_pct REAL,
                    disk_pct REAL,
                    temp_c REAL,
                    rsrp REAL,
                    sinr REAL,
                    cellular_up INTEGER NOT NULL DEFAULT 0,
                    wan_up INTEGER NOT NULL DEFAULT 0,
                    cell_rx_bytes INTEGER NOT NULL DEFAULT 0,
                    cell_tx_bytes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (resolution, ts_epoch)
                );

                CREATE TABLE IF NOT EXISTS sim_data_usage (
                    billing_cycle TEXT PRIMARY KEY,
                    rx_bytes INTEGER NOT NULL DEFAULT 0,
                    tx_bytes INTEGER NOT NULL DEFAULT 0,
                    last_iface_rx INTEGER NOT NULL DEFAULT 0,
                    last_iface_tx INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_event_logs_ts ON event_logs(timestamp DESC);
                CREATE INDEX IF NOT EXISTS idx_event_logs_cat ON event_logs(category);
                CREATE INDEX IF NOT EXISTS idx_notif_queue_status ON notification_queue(status, next_retry_at);
                CREATE INDEX IF NOT EXISTS idx_sms_messages_ts ON sms_messages(id DESC);
                CREATE INDEX IF NOT EXISTS idx_telemetry_res_ts ON telemetry_samples(resolution, ts_epoch DESC);
                """
            )
            # Safe additive column migrations for existing v1.1 SQLite DBs
            alarm_cols = {
                str(r["name"])
                for r in cur.execute("PRAGMA table_info(alarm_rules)").fetchall()
            }
            if "notify_channel_ids_json" not in alarm_cols:
                cur.execute(
                    "ALTER TABLE alarm_rules ADD COLUMN notify_channel_ids_json TEXT NOT NULL DEFAULT '[]'"
                )
            now = utc_now_iso()

            # Seed default admin if none exists
            row = cur.execute("SELECT id FROM users WHERE username = ?", (default_admin_user,)).fetchone()
            if row is None:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, must_change_password, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        default_admin_user,
                        hash_password(default_admin_password),
                        1 if default_admin_password == "irivadmin" else 0,
                        now,
                    ),
                )

            # Seed JWT secret key if absent
            if cur.execute("SELECT key FROM settings WHERE key = 'jwt_secret'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("jwt_secret", json.dumps(secrets.token_urlsafe(48)), now),
                )

            # Seed hardware settings
            default_hw = {
                "serial_port": serial_port,
                "serial_baudrate": serial_baudrate,
                "driver_override": "auto",  # auto | quectel | simcom | generic
                "gpio_chip": gpio_chip,
                "gpio_pin": gpio_pin,
                "gpio_pulse_seconds": gpio_pulse_seconds,
            }
            if cur.execute("SELECT key FROM settings WHERE key = 'hardware'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("hardware", json.dumps(default_hw), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'watchdog'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("watchdog", json.dumps(DEFAULT_WATCHDOG_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'network'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("network", json.dumps(DEFAULT_NETWORK_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'board_network'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("board_network", json.dumps(DEFAULT_BOARD_NETWORK_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'oled'").fetchone() is None:
                seeded_oled = json.loads(json.dumps(DEFAULT_OLED_CONFIG))
                seeded_oled["push_api"]["api_key"] = f"iriv_oled_{secrets.token_urlsafe(24)}"
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("oled", json.dumps(seeded_oled), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'updater'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("updater", json.dumps(DEFAULT_UPDATER_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'sms_remote'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("sms_remote", json.dumps(DEFAULT_SMS_REMOTE_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'telemetry'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("telemetry", json.dumps(DEFAULT_TELEMETRY_CONFIG), now),
                )

            if cur.execute("SELECT key FROM settings WHERE key = 'services_config'").fetchone() is None:
                cur.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("services_config", json.dumps(DEFAULT_SERVICES_CONFIG), now),
                )

            # Seed Thai carrier presets if empty
            count = cur.execute("SELECT COUNT(*) AS cnt FROM apn_profiles").fetchone()["cnt"]
            if count == 0:
                for p in DEFAULT_PRESETS:
                    cur.execute(
                        """
                        INSERT INTO apn_profiles (
                            name, carrier, apn, pdp_type, auth_type, username, password,
                            static_pdp_ip, network_mode, roaming_enabled, is_preset, is_active,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            p["name"],
                            p["carrier"],
                            p["apn"],
                            p["pdp_type"],
                            p["auth_type"],
                            p["username"],
                            p["password"],
                            p["static_pdp_ip"],
                            p["network_mode"],
                            p["roaming_enabled"],
                            p["is_preset"],
                            p["is_active"],
                            now,
                            now,
                        ),
                    )

            # Seed default alarm rule templates if empty (disabled by default)
            rule_count = cur.execute("SELECT COUNT(*) AS cnt FROM alarm_rules").fetchone()["cnt"]
            if rule_count == 0:
                for r in DEFAULT_ALARM_RULES:
                    cur.execute(
                        """
                        INSERT INTO alarm_rules (
                            name, enabled, metric, operator, threshold, duration_seconds,
                            cooldown_seconds, severity, oled_title, oled_message,
                            show_on_oled, oled_ttl_seconds, buzzer_pattern,
                            buzzer_repeat_interval, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            r["name"],
                            r["enabled"],
                            r["metric"],
                            r["operator"],
                            r["threshold"],
                            r["duration_seconds"],
                            r["cooldown_seconds"],
                            r["severity"],
                            r["oled_title"],
                            r["oled_message"],
                            r["show_on_oled"],
                            r["oled_ttl_seconds"],
                            r["buzzer_pattern"],
                            r["buzzer_repeat_interval"],
                            now,
                            now,
                        ),
                    )

            self._conn.commit()

    # ── Settings ──────────────────────────────────────────────────────────
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value_json FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return default
            return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), utc_now_iso()),
            )
            self._conn.commit()

    # ── Users ─────────────────────────────────────────────────────────────
    def get_user(self, username: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, username, password_hash, must_change_password, updated_at FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else None

    def update_user_password(self, username: str, new_password_hash: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = 0, updated_at = ?
                WHERE username = ?
                """,
                (new_password_hash, utc_now_iso(), username),
            )
            self._conn.commit()

    # ── APN Profiles ──────────────────────────────────────────────────────
    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["roaming_enabled"] = bool(d["roaming_enabled"])
        d["is_preset"] = bool(d["is_preset"])
        d["is_active"] = bool(d["is_active"])
        return d

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM apn_profiles ORDER BY is_active DESC, is_preset DESC, id ASC"
            ).fetchall()
            return [self._row_to_profile(r) for r in rows]

    def get_profile(self, profile_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM apn_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            return self._row_to_profile(row) if row else None

    def get_active_profile(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM apn_profiles WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            return self._row_to_profile(row) if row else None

    def create_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO apn_profiles (
                    name, carrier, apn, pdp_type, auth_type, username, password,
                    static_pdp_ip, network_mode, roaming_enabled, is_preset, is_active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
                """,
                (
                    data["name"],
                    data.get("carrier", ""),
                    data["apn"],
                    data.get("pdp_type", "IP"),
                    data.get("auth_type", "NONE"),
                    data.get("username", ""),
                    data.get("password", ""),
                    data.get("static_pdp_ip", ""),
                    data.get("network_mode", "AUTO"),
                    1 if data.get("roaming_enabled", False) else 0,
                    now,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_profile(int(cur.lastrowid))  # type: ignore[return-value]

    def update_profile(self, profile_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_profile(profile_id)
        if existing is None:
            return None
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE apn_profiles
                SET name = ?, carrier = ?, apn = ?, pdp_type = ?, auth_type = ?,
                    username = ?, password = ?, static_pdp_ip = ?, network_mode = ?,
                    roaming_enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data.get("name", existing["name"]),
                    data.get("carrier", existing["carrier"]),
                    data.get("apn", existing["apn"]),
                    data.get("pdp_type", existing["pdp_type"]),
                    data.get("auth_type", existing["auth_type"]),
                    data.get("username", existing["username"]),
                    data.get("password", existing["password"]),
                    data.get("static_pdp_ip", existing["static_pdp_ip"]),
                    data.get("network_mode", existing["network_mode"]),
                    1 if data.get("roaming_enabled", existing["roaming_enabled"]) else 0,
                    now,
                    profile_id,
                ),
            )
            self._conn.commit()
            return self.get_profile(profile_id)

    def delete_profile(self, profile_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM apn_profiles WHERE id = ? AND is_active = 0",
                (profile_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def set_active_profile(self, profile_id: int) -> dict[str, Any] | None:
        if self.get_profile(profile_id) is None:
            return None
        now = utc_now_iso()
        with self._lock:
            self._conn.execute("UPDATE apn_profiles SET is_active = 0")
            self._conn.execute(
                "UPDATE apn_profiles SET is_active = 1, updated_at = ? WHERE id = ?",
                (now, profile_id),
            )
            self._conn.commit()
            return self.get_profile(profile_id)

    # ── Event Logs ────────────────────────────────────────────────────────
    def add_log(
        self,
        level: str,
        category: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        details_str = json.dumps(details or {}, ensure_ascii=False)
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO event_logs (timestamp, level, category, message, details_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ts, level.upper(), category.upper(), message, details_str),
            )
            # Rolling retention: keep latest 2000 logs
            self._conn.execute(
                """
                DELETE FROM event_logs
                WHERE id NOT IN (SELECT id FROM event_logs ORDER BY id DESC LIMIT 2000)
                """
            )
            self._conn.commit()
            return {
                "id": int(cur.lastrowid),
                "timestamp": ts,
                "level": level.upper(),
                "category": category.upper(),
                "message": message,
                "details": details or {},
            }

    def list_logs(
        self,
        limit: int = 100,
        category: str | None = None,
        level: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if category and category.upper() != "ALL":
            clauses.append("category = ?")
            params.append(category.upper())
        if level and level.upper() != "ALL":
            clauses.append("level = ?")
            params.append(level.upper())
        if search:
            clauses.append("(message LIKE ? OR details_json LIKE ?)")
            pattern = f"%{search}%"
            params.extend([pattern, pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM event_logs {where_sql} ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))

        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
            result: list[dict[str, Any]] = []
            for row in rows:
                result.append(
                    {
                        "id": row["id"],
                        "timestamp": row["timestamp"],
                        "level": row["level"],
                        "category": row["category"],
                        "message": row["message"],
                        "details": json.loads(row["details_json"] or "{}"),
                    }
                )
            return result

    def clear_logs(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM event_logs")
            self._conn.commit()

    # ── Alarm Rules ───────────────────────────────────────────────────────
    @staticmethod
    def _row_to_alarm_rule(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["enabled"] = bool(d["enabled"])
        d["show_on_oled"] = bool(d["show_on_oled"])
        raw_ids = d.pop("notify_channel_ids_json", "[]")
        try:
            parsed = json.loads(raw_ids or "[]")
            d["notify_channel_ids"] = [int(x) for x in parsed if isinstance(x, (int, str)) and str(x).isdigit()]
        except Exception:
            d["notify_channel_ids"] = []
        return d

    def list_alarm_rules(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM alarm_rules ORDER BY id ASC").fetchall()
            return [self._row_to_alarm_rule(r) for r in rows]

    def get_alarm_rule(self, rule_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM alarm_rules WHERE id = ?", (rule_id,)).fetchone()
            return self._row_to_alarm_rule(row) if row else None

    def create_alarm_rule(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        notify_ids = [int(x) for x in (data.get("notify_channel_ids") or [])]
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO alarm_rules (
                    name, enabled, metric, operator, threshold, duration_seconds,
                    cooldown_seconds, severity, oled_title, oled_message,
                    show_on_oled, oled_ttl_seconds, buzzer_pattern,
                    buzzer_repeat_interval, notify_channel_ids_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"],
                    1 if data.get("enabled", True) else 0,
                    data["metric"],
                    data.get("operator", ">="),
                    float(data.get("threshold", 0.0)),
                    int(data.get("duration_seconds", 10)),
                    int(data.get("cooldown_seconds", 120)),
                    data.get("severity", "warning"),
                    data.get("oled_title", "ALARM"),
                    data.get("oled_message", ""),
                    1 if data.get("show_on_oled", True) else 0,
                    int(data.get("oled_ttl_seconds", 0)),
                    data.get("buzzer_pattern", "alarm"),
                    int(data.get("buzzer_repeat_interval", 0)),
                    json.dumps(notify_ids),
                    now,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_alarm_rule(int(cur.lastrowid))  # type: ignore[return-value]

    def update_alarm_rule(self, rule_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_alarm_rule(rule_id)
        if existing is None:
            return None
        now = utc_now_iso()
        notify_ids = (
            [int(x) for x in data["notify_channel_ids"]]
            if "notify_channel_ids" in data and data["notify_channel_ids"] is not None
            else list(existing.get("notify_channel_ids") or [])
        )
        with self._lock:
            self._conn.execute(
                """
                UPDATE alarm_rules
                SET name = ?, enabled = ?, metric = ?, operator = ?, threshold = ?,
                    duration_seconds = ?, cooldown_seconds = ?, severity = ?,
                    oled_title = ?, oled_message = ?, show_on_oled = ?,
                    oled_ttl_seconds = ?, buzzer_pattern = ?,
                    buzzer_repeat_interval = ?, notify_channel_ids_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data.get("name", existing["name"]),
                    1 if data.get("enabled", existing["enabled"]) else 0,
                    data.get("metric", existing["metric"]),
                    data.get("operator", existing["operator"]),
                    float(data.get("threshold", existing["threshold"])),
                    int(data.get("duration_seconds", existing["duration_seconds"])),
                    int(data.get("cooldown_seconds", existing["cooldown_seconds"])),
                    data.get("severity", existing["severity"]),
                    data.get("oled_title", existing["oled_title"]),
                    data.get("oled_message", existing["oled_message"]),
                    1 if data.get("show_on_oled", existing["show_on_oled"]) else 0,
                    int(data.get("oled_ttl_seconds", existing["oled_ttl_seconds"])),
                    data.get("buzzer_pattern", existing["buzzer_pattern"]),
                    int(data.get("buzzer_repeat_interval", existing["buzzer_repeat_interval"])),
                    json.dumps(notify_ids),
                    now,
                    rule_id,
                ),
            )
            self._conn.commit()
            return self.get_alarm_rule(rule_id)

    def delete_alarm_rule(self, rule_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM alarm_rules WHERE id = ?", (rule_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def list_all_settings(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
            return {str(r["key"]): json.loads(r["value_json"]) for r in rows}

    # ── Notification Channels ─────────────────────────────────────────────
    @staticmethod
    def _row_to_notification_channel(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["enabled"] = bool(d["enabled"])
        d["config"] = json.loads(d.pop("config_json", "{}") or "{}")
        d["events"] = json.loads(d.pop("events_json", '["alarm","watchdog"]') or '["alarm","watchdog"]')
        return d

    def list_notification_channels(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM notification_channels ORDER BY id ASC").fetchall()
            return [self._row_to_notification_channel(r) for r in rows]

    def get_notification_channel(self, channel_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM notification_channels WHERE id = ?",
                (channel_id,),
            ).fetchone()
            return self._row_to_notification_channel(row) if row else None

    def create_notification_channel(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO notification_channels (
                    name, channel_type, enabled, config_json, events_json, min_severity,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"],
                    data["channel_type"],
                    1 if data.get("enabled", True) else 0,
                    json.dumps(data.get("config") or {}, ensure_ascii=False),
                    json.dumps(data.get("events") or ["alarm", "watchdog"]),
                    data.get("min_severity", "warning"),
                    now,
                    now,
                ),
            )
            self._conn.commit()
            return self.get_notification_channel(int(cur.lastrowid))  # type: ignore[return-value]

    def update_notification_channel(self, channel_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_notification_channel(channel_id)
        if existing is None:
            return None
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE notification_channels
                SET name = ?, channel_type = ?, enabled = ?, config_json = ?,
                    events_json = ?, min_severity = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    data.get("name", existing["name"]),
                    data.get("channel_type", existing["channel_type"]),
                    1 if data.get("enabled", existing["enabled"]) else 0,
                    json.dumps(data.get("config", existing["config"]), ensure_ascii=False),
                    json.dumps(data.get("events", existing["events"])),
                    data.get("min_severity", existing["min_severity"]),
                    now,
                    channel_id,
                ),
            )
            self._conn.commit()
            return self.get_notification_channel(channel_id)

    def delete_notification_channel(self, channel_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM notification_channels WHERE id = ?", (channel_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ── Notification Queue ────────────────────────────────────────────────
    @staticmethod
    def _row_to_queue_item(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        return d

    def enqueue_notification(
        self,
        *,
        channel_id: int,
        channel_name: str,
        channel_type: str,
        event_type: str,
        severity: str,
        title: str,
        message: str,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 10,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO notification_queue (
                    channel_id, channel_name, channel_type, event_type, severity,
                    title, message, payload_json, status, attempts, max_attempts,
                    next_retry_at, last_error, created_at, sent_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, '', ?, NULL)
                """,
                (
                    channel_id,
                    channel_name,
                    channel_type,
                    event_type,
                    severity,
                    title,
                    message,
                    json.dumps(payload or {}, ensure_ascii=False),
                    max_attempts,
                    now,
                    now,
                ),
            )
            self._conn.execute(
                """
                DELETE FROM notification_queue
                WHERE id NOT IN (SELECT id FROM notification_queue ORDER BY id DESC LIMIT 1000)
                """
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM notification_queue WHERE id = ?", (int(cur.lastrowid),)).fetchone()
            return self._row_to_queue_item(row)  # type: ignore[arg-type]

    def list_notification_queue(self, limit: int = 100, status: str | None = None) -> list[dict[str, Any]]:
        params: list[Any] = []
        where = ""
        if status and status.lower() != "all":
            where = "WHERE status = ?"
            params.append(status.lower())
        params.append(max(1, min(limit, 500)))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM notification_queue {where} ORDER BY id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            return [self._row_to_queue_item(r) for r in rows]

    def get_due_notifications(self, now_iso: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM notification_queue
                WHERE status IN ('pending', 'failed')
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                ORDER BY id ASC
                LIMIT ?
                """,
                (now_iso, limit),
            ).fetchall()
            return [self._row_to_queue_item(r) for r in rows]

    def update_notification_queue_item(
        self,
        item_id: int,
        *,
        status: str,
        attempts: int,
        next_retry_at: str | None = None,
        last_error: str = "",
        sent_at: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE notification_queue
                SET status = ?, attempts = ?, next_retry_at = ?, last_error = ?, sent_at = ?
                WHERE id = ?
                """,
                (status, attempts, next_retry_at, last_error, sent_at, item_id),
            )
            self._conn.commit()

    def reset_failed_notifications(self) -> int:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE notification_queue
                SET status = 'pending', next_retry_at = ?
                WHERE status IN ('failed', 'pending')
                """,
                (now,),
            )
            self._conn.commit()
            return int(cur.rowcount)

    # ── SMS Messages ──────────────────────────────────────────────────────
    def add_sms_message(
        self,
        *,
        direction: str,
        phone: str,
        body: str,
        status: str = "ok",
        command_executed: str = "",
        modem_index: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO sms_messages (direction, phone, body, status, command_executed, modem_index, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (direction, phone, body, status, command_executed, modem_index, now),
            )
            self._conn.execute(
                "DELETE FROM sms_messages WHERE id NOT IN (SELECT id FROM sms_messages ORDER BY id DESC LIMIT 500)"
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM sms_messages WHERE id = ?", (int(cur.lastrowid),)).fetchone()
            return dict(row)  # type: ignore[arg-type]

    def list_sms_messages(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM sms_messages ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Telemetry Ring Buffer & SIM Data Usage ────────────────────────────
    def insert_telemetry_sample(
        self,
        *,
        resolution: str,
        ts_epoch: int,
        cpu_pct: float | None,
        mem_pct: float | None,
        disk_pct: float | None,
        temp_c: float | None,
        rsrp: float | None,
        sinr: float | None,
        cellular_up: bool,
        wan_up: bool,
        cell_rx_bytes: int,
        cell_tx_bytes: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO telemetry_samples (
                    resolution, ts_epoch, cpu_pct, mem_pct, disk_pct, temp_c,
                    rsrp, sinr, cellular_up, wan_up, cell_rx_bytes, cell_tx_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolution,
                    int(ts_epoch),
                    cpu_pct,
                    mem_pct,
                    disk_pct,
                    temp_c,
                    rsrp,
                    sinr,
                    1 if cellular_up else 0,
                    1 if wan_up else 0,
                    int(cell_rx_bytes),
                    int(cell_tx_bytes),
                ),
            )
            self._conn.commit()

    def list_telemetry_samples(self, resolution: str, since_epoch: int, limit: int = 1500) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM telemetry_samples
                WHERE resolution = ? AND ts_epoch >= ?
                ORDER BY ts_epoch ASC
                LIMIT ?
                """,
                (resolution, int(since_epoch), max(1, min(limit, 2000))),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["cellular_up"] = bool(d["cellular_up"])
                d["wan_up"] = bool(d["wan_up"])
                out.append(d)
            return out

    def count_telemetry_samples(self, resolution: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM telemetry_samples WHERE resolution = ?",
                (resolution,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def prune_telemetry_samples(self, resolution: str, older_than_epoch: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM telemetry_samples WHERE resolution = ? AND ts_epoch < ?",
                (resolution, int(older_than_epoch)),
            )
            self._conn.commit()
            return int(cur.rowcount)

    def get_sim_data_usage(self, billing_cycle: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sim_data_usage WHERE billing_cycle = ?",
                (billing_cycle,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_sim_data_usage(
        self,
        billing_cycle: str,
        *,
        rx_bytes: int,
        tx_bytes: int,
        last_iface_rx: int,
        last_iface_tx: int,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sim_data_usage (billing_cycle, rx_bytes, tx_bytes, last_iface_rx, last_iface_tx, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(billing_cycle) DO UPDATE SET
                    rx_bytes = excluded.rx_bytes,
                    tx_bytes = excluded.tx_bytes,
                    last_iface_rx = excluded.last_iface_rx,
                    last_iface_tx = excluded.last_iface_tx,
                    updated_at = excluded.updated_at
                """,
                (billing_cycle, int(rx_bytes), int(tx_bytes), int(last_iface_rx), int(last_iface_tx), now),
            )
            self._conn.commit()
            return self.get_sim_data_usage(billing_cycle)  # type: ignore[return-value]

    def reset_sim_data_usage(self, billing_cycle: str, last_iface_rx: int = 0, last_iface_tx: int = 0) -> dict[str, Any]:
        return self.upsert_sim_data_usage(
            billing_cycle,
            rx_bytes=0,
            tx_bytes=0,
            last_iface_rx=last_iface_rx,
            last_iface_tx=last_iface_tx,
        )

    # ── Transactional Restore Helpers (Config Backup/Clone) ───────────────
    def replace_apn_profiles(self, profiles: list[dict[str, Any]]) -> int:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute("DELETE FROM apn_profiles")
            count = 0
            has_active = any(bool(p.get("is_active")) for p in profiles)
            for idx, p in enumerate(profiles):
                is_active = 1 if (bool(p.get("is_active")) or (not has_active and idx == 0)) else 0
                self._conn.execute(
                    """
                    INSERT INTO apn_profiles (
                        name, carrier, apn, pdp_type, auth_type, username, password,
                        static_pdp_ip, network_mode, roaming_enabled, is_preset, is_active,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p["name"],
                        p.get("carrier", ""),
                        p["apn"],
                        p.get("pdp_type", "IP"),
                        p.get("auth_type", "NONE"),
                        p.get("username", ""),
                        p.get("password", ""),
                        p.get("static_pdp_ip", ""),
                        p.get("network_mode", "AUTO"),
                        1 if p.get("roaming_enabled", False) else 0,
                        1 if p.get("is_preset", False) else 0,
                        is_active,
                        now,
                        now,
                    ),
                )
                count += 1
            self._conn.commit()
            return count

    def replace_alarm_rules(self, rules: list[dict[str, Any]]) -> int:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute("DELETE FROM alarm_rules")
            count = 0
            for r in rules:
                notify_ids = [int(x) for x in (r.get("notify_channel_ids") or [])]
                self._conn.execute(
                    """
                    INSERT INTO alarm_rules (
                        name, enabled, metric, operator, threshold, duration_seconds,
                        cooldown_seconds, severity, oled_title, oled_message,
                        show_on_oled, oled_ttl_seconds, buzzer_pattern,
                        buzzer_repeat_interval, notify_channel_ids_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r["name"],
                        1 if r.get("enabled", False) else 0,
                        r["metric"],
                        r.get("operator", ">="),
                        float(r.get("threshold", 0.0)),
                        int(r.get("duration_seconds", 10)),
                        int(r.get("cooldown_seconds", 120)),
                        r.get("severity", "warning"),
                        r.get("oled_title", "ALARM"),
                        r.get("oled_message", ""),
                        1 if r.get("show_on_oled", True) else 0,
                        int(r.get("oled_ttl_seconds", 0)),
                        r.get("buzzer_pattern", "alarm"),
                        int(r.get("buzzer_repeat_interval", 0)),
                        json.dumps(notify_ids),
                        now,
                        now,
                    ),
                )
                count += 1
            self._conn.commit()
            return count

    def replace_notification_channels(self, channels: list[dict[str, Any]]) -> int:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute("DELETE FROM notification_channels")
            count = 0
            for ch in channels:
                self._conn.execute(
                    """
                    INSERT INTO notification_channels (
                        name, channel_type, enabled, config_json, events_json, min_severity,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ch["name"],
                        ch["channel_type"],
                        1 if ch.get("enabled", True) else 0,
                        json.dumps(ch.get("config") or {}, ensure_ascii=False),
                        json.dumps(ch.get("events") or ["alarm", "watchdog"]),
                        ch.get("min_severity", "warning"),
                        now,
                        now,
                    ),
                )
                count += 1
            self._conn.commit()
            return count
