"""Pydantic request/response schemas for IRIV Manager."""

from __future__ import annotations

import ipaddress
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Auth ──────────────────────────────────────────────────────────────────────
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserInfo(BaseModel):
    username: str
    must_change_password: bool = False
    mode: Literal["hardware", "mock"] = "mock"
    role: Literal["admin", "support"] = "admin"


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


# ── SIM & Profiles ────────────────────────────────────────────────────────────
class SimUnlockRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=8, pattern=r"^\d{4,8}$")


class SimPinLockRequest(BaseModel):
    enabled: bool
    pin: str = Field(min_length=4, max_length=8, pattern=r"^\d{4,8}$")


class SimChangePinRequest(BaseModel):
    old_pin: str = Field(min_length=4, max_length=8, pattern=r"^\d{4,8}$")
    new_pin: str = Field(min_length=4, max_length=8, pattern=r"^\d{4,8}$")


class ApnProfileBase(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    carrier: str = Field(default="", max_length=64)
    apn: str = Field(min_length=1, max_length=100)
    pdp_type: Literal["IP", "IPV6", "IPV4V6"] = "IP"
    auth_type: Literal["NONE", "PAP", "CHAP"] = "NONE"
    username: str = Field(default="", max_length=64)
    password: str = Field(default="", max_length=64)
    static_pdp_ip: str = Field(default="", max_length=64)
    network_mode: Literal["AUTO", "LTE", "WCDMA"] = "AUTO"
    roaming_enabled: bool = False

    @field_validator("apn")
    @classmethod
    def validate_apn(cls, v: str) -> str:
        v = v.strip()
        if any(ch in v for ch in ('"', "\r", "\n", " ")):
            raise ValueError("APN must not contain quotes, spaces, or newlines")
        return v

    @field_validator("static_pdp_ip")
    @classmethod
    def validate_static_pdp_ip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return ""
        # Validate IPv4 or IPv6
        ipaddress.ip_address(v)
        return v


class ApnProfileCreate(ApnProfileBase):
    pass


class ApnProfileUpdate(ApnProfileBase):
    pass


class ApnProfileOut(ApnProfileBase):
    id: int
    is_preset: bool
    is_active: bool
    created_at: str
    updated_at: str


class ApplyStepResult(BaseModel):
    step: str
    command: str | None = None
    ok: bool
    detail: str = ""


class ProfileApplyResponse(BaseModel):
    ok: bool
    profile: ApnProfileOut
    steps: list[ApplyStepResult]
    assigned_ip: str | None = None


# ── Network & Routing ─────────────────────────────────────────────────────────
class NetworkConfigUpdate(BaseModel):
    cellular_interface: str = Field(default="usb0", min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9._-]+$")
    ip_mode: Literal["dhcp", "static"] = "dhcp"
    static_ip: str = ""
    prefix_length: int = Field(default=24, ge=8, le=32)
    gateway: str = ""
    dns_primary: str = ""
    dns_secondary: str = ""
    routing_mode: Literal["eth_primary", "cellular_primary", "custom"] = "eth_primary"
    eth_interface: str = Field(default="eth0", min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9._-]+$")
    eth_metric: int = Field(default=100, ge=10, le=2000)
    cellular_metric: int = Field(default=400, ge=10, le=2000)

    @field_validator("static_ip", "gateway", "dns_primary", "dns_secondary")
    @classmethod
    def validate_optional_ipv4(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return ""
        ipaddress.IPv4Address(v)
        return v


class UsbModeRequest(BaseModel):
    mode: Literal["ECM", "QMI", "MBIM", "RNDIS"]
    reboot_now: bool = True


_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
_LEASE_RE = re.compile(r"^\d+[smhd]$", re.IGNORECASE)


class WanPriorityItem(BaseModel):
    interface: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9._-]+$")
    enabled: bool = True
    custom_metric: int = Field(default=100, ge=10, le=2000)


class WanPriorityUpdate(BaseModel):
    wan_priority: list[WanPriorityItem] = Field(min_length=1, max_length=16)
    use_custom_metrics: bool = False

    @field_validator("wan_priority")
    @classmethod
    def validate_unique_interfaces(cls, items: list[WanPriorityItem]) -> list[WanPriorityItem]:
        seen: set[str] = set()
        for item in items:
            if item.interface in seen:
                raise ValueError(f"Duplicate interface in WAN priority list: {item.interface}")
            seen.add(item.interface)
        return items


class StaticRouteCreate(BaseModel):
    destination: str = Field(min_length=3, max_length=43)
    gateway: str = ""
    interface: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9._-]+$")
    metric: int = Field(default=100, ge=1, le=9999)
    comment: str = Field(default="", max_length=120)

    @field_validator("destination")
    @classmethod
    def validate_destination_cidr(cls, v: str) -> str:
        v = v.strip()
        if v.lower() == "default":
            raise ValueError("Use WAN Priority for default routes instead of Static Routes")
        net = ipaddress.IPv4Network(v, strict=False)
        return str(net)

    @field_validator("gateway")
    @classmethod
    def validate_optional_gateway(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return ""
        ipaddress.IPv4Address(v)
        return v


class DhcpReservationItem(BaseModel):
    mac: str = Field(min_length=17, max_length=17)
    ip: str = Field(min_length=7, max_length=15)
    hostname: str = Field(default="", max_length=63)

    @field_validator("mac")
    @classmethod
    def validate_mac(cls, v: str) -> str:
        v = v.strip().lower().replace("-", ":")
        if not _MAC_RE.match(v):
            raise ValueError("Invalid MAC address format (expected AA:BB:CC:DD:EE:FF)")
        return v

    @field_validator("ip")
    @classmethod
    def validate_ip(cls, v: str) -> str:
        v = v.strip()
        ipaddress.IPv4Address(v)
        return v

    @field_validator("hostname")
    @classmethod
    def validate_hostname(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return ""
        if not re.match(r"^[a-zA-Z0-9._-]+$", v):
            raise ValueError("Hostname may only contain letters, numbers, dots, underscores, and hyphens")
        return v


class DhcpServerConfig(BaseModel):
    gateway_ip: str = Field(min_length=7, max_length=15)
    prefix_length: int = Field(default=24, ge=8, le=30)
    range_start: str = Field(min_length=7, max_length=15)
    range_end: str = Field(min_length=7, max_length=15)
    lease_time: str = Field(default="12h", min_length=2, max_length=12)
    dns_servers: list[str] = Field(default_factory=lambda: ["8.8.8.8", "1.1.1.1"], max_length=4)
    internet_mode: Literal["isolated", "auto_wan", "pin_wan"] = "isolated"
    pinned_wan: str = Field(default="", max_length=32)
    reservations: list[DhcpReservationItem] = Field(default_factory=list, max_length=64)

    @field_validator("gateway_ip", "range_start", "range_end")
    @classmethod
    def validate_ipv4_required(cls, v: str) -> str:
        v = v.strip()
        ipaddress.IPv4Address(v)
        return v

    @field_validator("lease_time")
    @classmethod
    def validate_lease_time(cls, v: str) -> str:
        v = v.strip().lower()
        if v == "infinite":
            return v
        if not _LEASE_RE.match(v):
            raise ValueError("Lease time must look like '12h', '24h', '30m', '7d', or 'infinite'")
        return v

    @field_validator("dns_servers")
    @classmethod
    def validate_dns_list(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in items:
            s = item.strip()
            if not s:
                continue
            ipaddress.IPv4Address(s)
            if s not in cleaned:
                cleaned.append(s)
        return cleaned

    @field_validator("pinned_wan")
    @classmethod
    def validate_pinned_wan(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(r"^[a-zA-Z0-9._-]+$", v):
            raise ValueError("Invalid pinned WAN interface name")
        return v

    @model_validator(mode="after")
    def validate_dhcp_subnet(self) -> "DhcpServerConfig":
        gw = ipaddress.IPv4Address(self.gateway_ip)
        iface_net = ipaddress.IPv4Interface(f"{self.gateway_ip}/{self.prefix_length}")
        network = iface_net.network
        if gw == network.network_address or gw == network.broadcast_address:
            raise ValueError("Gateway IP cannot be the network or broadcast address")

        start = ipaddress.IPv4Address(self.range_start)
        end = ipaddress.IPv4Address(self.range_end)
        if start not in network or end not in network:
            raise ValueError(f"DHCP range ({start} - {end}) must be inside subnet {network}")
        if start == network.network_address or end == network.broadcast_address:
            raise ValueError("DHCP range cannot include network or broadcast address")
        if start > end:
            raise ValueError("DHCP range_start must be less than or equal to range_end")
        if start <= gw <= end:
            raise ValueError("DHCP range must not overlap with the Gateway IP")

        seen_macs: set[str] = set()
        seen_ips: set[str] = set()
        for res in self.reservations:
            res_ip = ipaddress.IPv4Address(res.ip)
            if res_ip not in network or res_ip == gw or res_ip in (network.network_address, network.broadcast_address):
                raise ValueError(f"Reservation IP {res.ip} must be a valid host inside {network} and not equal to gateway")
            if res.mac in seen_macs:
                raise ValueError(f"Duplicate MAC address in reservations: {res.mac}")
            if res.ip in seen_ips:
                raise ValueError(f"Duplicate IP address in reservations: {res.ip}")
            seen_macs.add(res.mac)
            seen_ips.add(res.ip)

        if self.internet_mode == "pin_wan" and not self.pinned_wan:
            raise ValueError("pinned_wan interface is required when internet_mode is 'pin_wan'")
        return self


class InterfaceConfigUpdate(BaseModel):
    mode: Literal["dhcp_client", "static", "router"] = "dhcp_client"
    static_ip: str = ""
    prefix_length: int = Field(default=24, ge=8, le=32)
    gateway: str = ""
    dns_servers: list[str] = Field(default_factory=lambda: ["8.8.8.8", "1.1.1.1"], max_length=4)
    dhcp: DhcpServerConfig | None = None

    @field_validator("static_ip", "gateway")
    @classmethod
    def validate_opt_ipv4(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return ""
        ipaddress.IPv4Address(v)
        return v

    @field_validator("dns_servers")
    @classmethod
    def validate_dns_servers(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in items:
            s = item.strip()
            if not s:
                continue
            ipaddress.IPv4Address(s)
            if s not in cleaned:
                cleaned.append(s)
        return cleaned

    @model_validator(mode="after")
    def validate_mode_requirements(self) -> "InterfaceConfigUpdate":
        if self.mode == "static" and not self.static_ip:
            raise ValueError("static_ip is required when mode is 'static'")
        if self.mode == "router" and self.dhcp is None:
            raise ValueError("dhcp configuration is required when mode is 'router'")
        return self


class WifiConfigUpdate(BaseModel):
    interface: str = Field(default="wlan0", min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9._-]+$")
    mode: Literal["ap", "client", "disabled"] = "ap"
    ap_ssid: str = Field(default="iriv", max_length=32)
    ap_password: str = Field(default="iriv1234", max_length=63)
    ap_band: Literal["bg", "a"] = "bg"
    ap_channel: int = Field(default=6, ge=1, le=165)
    ap_dhcp: DhcpServerConfig | None = None
    client_ssid: str = Field(default="", max_length=32)
    client_password: str = Field(default="", max_length=63)

    @model_validator(mode="after")
    def validate_wifi_mode(self) -> "WifiConfigUpdate":
        if self.mode == "ap":
            if not self.ap_ssid.strip():
                raise ValueError("AP SSID is required in Access Point mode")
            if self.ap_password and len(self.ap_password) < 8:
                raise ValueError("WPA2 AP password must be at least 8 characters (or blank for open network)")
            if self.ap_dhcp is None:
                raise ValueError("ap_dhcp configuration is required in Access Point mode")
        elif self.mode == "client":
            if not self.client_ssid.strip():
                raise ValueError("Target Wi-Fi SSID is required in Client mode")
        return self


# ── Watchdog ──────────────────────────────────────────────────────────────────
class WatchdogConfigUpdate(BaseModel):
    enabled: bool = True
    interval_seconds: int = Field(default=30, ge=10, le=3600)
    ping_targets: list[str] = Field(default_factory=lambda: ["8.8.8.8", "1.1.1.1"], min_length=1, max_length=5)
    ping_timeout_seconds: int = Field(default=4, ge=1, le=20)
    fail_threshold: int = Field(default=3, ge=1, le=20)
    enable_interface_bounce: bool = True
    enable_soft_reset: bool = True
    enable_hard_reset: bool = True
    hard_reset_cooldown_seconds: int = Field(default=300, ge=30, le=7200)

    @field_validator("ping_targets")
    @classmethod
    def validate_targets(cls, targets: list[str]) -> list[str]:
        cleaned: list[str] = []
        for t in targets:
            t = t.strip()
            if not t:
                continue
            if any(c in t for c in (";", "|", "&", "`", "$", " ", "\n", "\r")):
                raise ValueError(f"Invalid ping target: {t}")
            cleaned.append(t)
        if not cleaned:
            raise ValueError("At least one valid ping target is required")
        return cleaned


# ── Console & Diagnostics ─────────────────────────────────────────────────────
class ATCommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=256)
    timeout: float = Field(default=5.0, ge=0.5, le=30.0)


class PingTestRequest(BaseModel):
    target: str = Field(default="8.8.8.8", min_length=1, max_length=128)
    count: int = Field(default=4, ge=1, le=10)
    interface: str | None = None

    @field_validator("target")
    @classmethod
    def validate_target(cls, v: str) -> str:
        v = v.strip()
        if any(c in v for c in (";", "|", "&", "`", "$", " ", "\n", "\r")):
            raise ValueError("Invalid host/IP")
        return v


class DnsTestRequest(BaseModel):
    hostname: str = Field(default="google.com", min_length=1, max_length=128)


# ── Hardware Settings ─────────────────────────────────────────────────────────
class HardwareSettingsUpdate(BaseModel):
    serial_port: str = Field(default="auto", min_length=1, max_length=64)
    serial_baudrate: int = Field(default=115200, ge=9600, le=921600)
    driver_override: Literal["auto", "quectel", "simcom", "generic"] = "auto"
    gpio_chip: str = Field(default="auto", min_length=1, max_length=32)
    gpio_pin: int = Field(default=6, ge=0, le=53)
    gpio_pulse_seconds: float = Field(default=3.0, ge=0.5, le=15.0)


# ── Simulator Controls (Mock Mode Only) ───────────────────────────────────────
class SimulatorUpdateRequest(BaseModel):
    sim_state: Literal["READY", "SIM PIN", "SIM PUK", "NOT INSERTED"] | None = None
    signal_preset: Literal["EXCELLENT", "GOOD", "FAIR", "POOR", "NO_SIGNAL"] | None = None
    simulate_outage: bool | None = None
    carrier: str | None = None
    assigned_ip: str | None = None
    eth_connected: bool | None = None


# ── Remote Support (Cloudflare Tunnel & Web Terminal) ─────────────────────────
class TunnelStartRequest(BaseModel):
    mode: Literal["quick", "named"] = "quick"
    duration_minutes: int = Field(default=60, ge=0, le=1440)
    enable_support_passcode: bool = True


class TunnelExtendRequest(BaseModel):
    extra_minutes: int = Field(default=30, ge=5, le=240)


class RemoteConfigUpdate(BaseModel):
    default_duration_minutes: int | None = Field(default=None, ge=15, le=1440)
    default_enable_support_passcode: bool | None = None
    named_tunnel_token: str | None = Field(default=None, max_length=2048)
    named_hostname_hint: str | None = Field(default=None, max_length=256)


# ── System Auto-Updater ───────────────────────────────────────────────────────
class UpdaterConfigUpdate(BaseModel):
    enabled: bool | None = None
    check_interval_hours: int | None = Field(default=None, ge=1, le=168)
    auto_install: bool | None = None
    maintenance_window: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    channel: Literal["release", "branch"] | None = None
    branch: str | None = Field(default=None, min_length=1, max_length=80)
    github_repo: str | None = Field(default=None, min_length=3, max_length=160)


class UpdaterApplyRequest(BaseModel):
    force: bool = False


class UpdaterRollbackRequest(BaseModel):
    backup_id: str = Field(min_length=1, max_length=120, pattern=r"^[a-zA-Z0-9._-]+$")
    restore_db: bool = False


# ── OLED Display Controller ───────────────────────────────────────────────────
OLED_PAGE_IDS = ("system", "network", "cellular", "remote", "custom_text", "wifi_ap", "qr_code", "logo")


class OledHardwareUpdate(BaseModel):
    i2c_bus: int = Field(default=1, ge=0, le=15)
    i2c_address: str = Field(default="0x3c", min_length=2, max_length=6)
    driver: Literal["ssd1306", "sh1106"] = "ssd1306"
    width: Literal[128] = 128
    height: Literal[32, 64] = 64
    rotation: Literal[0, 180] = 0

    @field_validator("i2c_address")
    @classmethod
    def validate_i2c_address(cls, v: str) -> str:
        s = v.strip().lower()
        if not s.startswith("0x"):
            s = f"0x{s}"
        try:
            addr = int(s, 16)
        except ValueError as exc:
            raise ValueError("I2C address must be a valid hex byte like 0x3c or 0x3d") from exc
        if not (0x03 <= addr <= 0x77):
            raise ValueError("I2C address must be between 0x03 and 0x77")
        return f"0x{addr:02x}"


class OledPageItem(BaseModel):
    id: Literal["system", "network", "cellular", "remote", "custom_text", "wifi_ap", "qr_code", "logo"]
    enabled: bool = True


class OledDisplayConfigUpdate(BaseModel):
    contrast: int = Field(default=200, ge=0, le=255)
    invert: bool = False
    preview_theme: Literal["cyan", "white", "yellow_blue"] = "yellow_blue"
    dim_after_seconds: int = Field(default=60, ge=0, le=86400)
    dim_contrast: int = Field(default=20, ge=0, le=255)
    sleep_after_seconds: int = Field(default=300, ge=0, le=86400)
    pixel_shift: bool = True
    splash_enabled: bool = True
    splash_seconds: int = Field(default=4, ge=1, le=15)
    cycle_seconds: int = Field(default=5, ge=2, le=120)
    pages: list[OledPageItem] = Field(min_length=1, max_length=12)

    @field_validator("pages")
    @classmethod
    def validate_unique_pages(cls, items: list[OledPageItem]) -> list[OledPageItem]:
        seen: set[str] = set()
        for item in items:
            if item.id in seen:
                raise ValueError(f"Duplicate OLED page ID: {item.id}")
            seen.add(item.id)
        return items


class OledCustomTextUpdate(BaseModel):
    title: str = Field(default="Cytron IRIV", max_length=32)
    lines: list[str] = Field(default_factory=lambda: ["", "", ""], max_length=6)


class OledQrConfigUpdate(BaseModel):
    source: Literal["webui", "wifi_ap", "remote", "custom"] = "webui"
    webui_interface: Literal["wlan0", "eth0", "eth1", "cellular", "auto"] = "auto"
    custom_content: str = Field(default="", max_length=256)
    label: str = Field(default="Web UI", max_length=32)
    show_wifi_password: bool = True


class OledButtonConfigUpdate(BaseModel):
    enabled: bool = True
    gpio_chip: str = Field(default="auto", min_length=1, max_length=32)
    gpio_pin: int = Field(default=4, ge=0, le=53)
    active_low: bool = True
    long_press_ms: int = Field(default=1500, ge=400, le=5000)
    short_press_action: Literal["next_page", "wake_only"] = "next_page"
    long_press_action: Literal["toggle_power", "show_qr", "show_network"] = "toggle_power"
    shutdown_hold_enabled: bool = True
    shutdown_hold_ms: int = Field(default=5000, ge=3000, le=10000)


class OledBuzzerConfigUpdate(BaseModel):
    enabled: bool = True
    gpio_chip: str = Field(default="auto", min_length=1, max_length=32)
    gpio_pin: int = Field(default=19, ge=0, le=53)
    active_high: bool = True
    beep_on_button: bool = True
    button_short_ms: int = Field(default=60, ge=15, le=1000)
    button_long_ms: int = Field(default=160, ge=30, le=2000)
    mute: bool = False


class OledPushApiConfigUpdate(BaseModel):
    enabled: bool = True
    allow_localhost_no_key: bool = False
    default_ttl_seconds: int = Field(default=15, ge=1, le=3600)


class OledConfigUpdate(BaseModel):
    enabled: bool | None = None
    power_on: bool | None = None
    display: OledDisplayConfigUpdate | None = None
    custom_text: OledCustomTextUpdate | None = None
    qr_code: OledQrConfigUpdate | None = None
    button: OledButtonConfigUpdate | None = None
    buzzer: OledBuzzerConfigUpdate | None = None
    push_api: OledPushApiConfigUpdate | None = None
    auto_takeover: bool | None = None


class OledControlRequest(BaseModel):
    action: Literal[
        "power_on",
        "power_off",
        "wake",
        "sleep",
        "next_page",
        "prev_page",
        "goto_page",
        "test_pattern",
        "simulate_button",
    ]
    page_id: Literal["system", "network", "cellular", "remote", "custom_text", "wifi_ap", "qr_code", "logo"] | None = None
    press_type: Literal["short", "long", "shutdown_hold"] | None = None


class OledLogoUploadRequest(BaseModel):
    image_b64: str = Field(min_length=10, max_length=4_000_000)
    threshold: int = Field(default=128, ge=0, le=255)
    dither: bool = False
    invert: bool = False


BuzzerPatternName = Literal[
    "none",
    "click",
    "long_click",
    "single",
    "double",
    "triple",
    "warning",
    "alarm",
    "sos",
    "continuous_pulse",
]

AlarmMetricName = Literal[
    "temperature_c",
    "cpu_percent",
    "memory_percent",
    "disk_percent",
    "cellular_connected",
    "cellular_rsrp",
    "watchdog_failures",
    "eth0_up",
    "sim_data_used_percent",
]

AlarmOperatorName = Literal[">", ">=", "<", "<=", "==", "!="]


class OledPushMessageRequest(BaseModel):
    title: str = Field(default="MESSAGE", max_length=32)
    message: str = Field(default="", max_length=300)
    lines: list[str] | None = Field(default=None, max_length=6)
    ttl_seconds: int | None = Field(default=None, ge=1, le=3600)
    priority: Literal["normal", "alert"] = "normal"
    wake_screen: bool = True
    buzzer_pattern: BuzzerPatternName = "none"

    @model_validator(mode="after")
    def validate_has_content(self) -> "OledPushMessageRequest":
        has_msg = bool(self.message and self.message.strip())
        has_lines = bool(self.lines and any(l.strip() for l in self.lines))
        if not has_msg and not has_lines:
            raise ValueError("Either 'message' or non-empty 'lines' is required")
        return self


class BuzzerBeepRequest(BaseModel):
    pattern: BuzzerPatternName | None = None
    duration_ms: int | None = Field(default=None, ge=15, le=3000)
    repeat: int = Field(default=1, ge=1, le=10)
    gap_ms: int = Field(default=100, ge=20, le=2000)


class AlarmRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    metric: AlarmMetricName
    operator: AlarmOperatorName = ">="
    threshold: float
    duration_seconds: int = Field(default=10, ge=0, le=3600)
    cooldown_seconds: int = Field(default=120, ge=5, le=86400)
    severity: Literal["warning", "critical"] = "warning"
    oled_title: str = Field(default="ALARM", min_length=1, max_length=32)
    oled_message: str = Field(default="{name}: {value}", max_length=240)
    show_on_oled: bool = True
    oled_ttl_seconds: int = Field(default=0, ge=0, le=3600)
    buzzer_pattern: BuzzerPatternName = "alarm"
    buzzer_repeat_interval: int = Field(default=0, ge=0, le=3600)
    notify_channel_ids: list[int] = Field(default_factory=list, max_length=32)


class AlarmRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    enabled: bool | None = None
    metric: AlarmMetricName | None = None
    operator: AlarmOperatorName | None = None
    threshold: float | None = None
    duration_seconds: int | None = Field(default=None, ge=0, le=3600)
    cooldown_seconds: int | None = Field(default=None, ge=5, le=86400)
    severity: Literal["warning", "critical"] | None = None
    oled_title: str | None = Field(default=None, min_length=1, max_length=32)
    oled_message: str | None = Field(default=None, max_length=240)
    show_on_oled: bool | None = None
    oled_ttl_seconds: int | None = Field(default=None, ge=0, le=3600)
    buzzer_pattern: BuzzerPatternName | None = None
    buzzer_repeat_interval: int | None = Field(default=None, ge=0, le=3600)
    notify_channel_ids: list[int] | None = Field(default=None, max_length=32)


class AlarmTriggerRequest(BaseModel):
    title: str = Field(default="ALARM", min_length=1, max_length=32)
    message: str = Field(default="", max_length=300)
    lines: list[str] | None = Field(default=None, max_length=6)
    severity: Literal["warning", "critical"] = "critical"
    buzzer_pattern: BuzzerPatternName = "alarm"
    buzzer_repeat_interval: int = Field(default=0, ge=0, le=3600)
    ttl_seconds: int = Field(default=0, ge=0, le=3600)
    show_on_oled: bool = True

    @model_validator(mode="after")
    def validate_alarm_content(self) -> "AlarmTriggerRequest":
        has_msg = bool(self.message and self.message.strip())
        has_lines = bool(self.lines and any(l.strip() for l in self.lines))
        if not has_msg and not has_lines:
            raise ValueError("Either 'message' or non-empty 'lines' is required")
        return self


class AlarmAckRequest(BaseModel):
    alarm_id: str | None = Field(default=None, max_length=64)


class GenericActionResponse(BaseModel):
    ok: bool
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


# ── System Identity, Timezone & Hardware RTC (v1.2) ───────────────────────────
_HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


class HostnameUpdateRequest(BaseModel):
    hostname: str = Field(min_length=1, max_length=63)

    @field_validator("hostname")
    @classmethod
    def validate_rfc1123(cls, v: str) -> str:
        s = v.strip()
        if not _HOSTNAME_RE.match(s):
            raise ValueError("Hostname must match RFC-1123 (letters, digits, hyphens; cannot start or end with hyphen)")
        return s


class TimeConfigUpdateRequest(BaseModel):
    timezone: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_/+.-]+$")
    ntp_enabled: bool = True
    manual_time_iso: str | None = Field(default=None, max_length=40)


class RtcSyncRequest(BaseModel):
    direction: Literal["system_to_rtc", "rtc_to_system"] = "system_to_rtc"


# ── Config Backup / Restore / Clone (v1.2) ────────────────────────────────────
class BackupExportRequest(BaseModel):
    mode: Literal["clone", "full_encrypted"] = "clone"
    passphrase: str = Field(default="", max_length=256)
    include_sections: list[str] | None = None


class BackupPreviewRequest(BaseModel):
    bundle: dict[str, Any]
    passphrase: str = Field(default="", max_length=256)


class BackupRestoreRequest(BaseModel):
    bundle: dict[str, Any]
    passphrase: str = Field(default="", max_length=256)
    sections: list[str] | None = None


# ── Telemetry History & SIM Data Quota (v1.2) ─────────────────────────────────
class TelemetryQuotaUpdate(BaseModel):
    enabled: bool = True
    quota_enabled: bool = False
    quota_gb: float = Field(default=20.0, ge=0.1, le=10000.0)
    reset_day: int = Field(default=1, ge=1, le=28)
    warn_percent: int = Field(default=80, ge=10, le=99)
    crit_percent: int = Field(default=95, ge=20, le=100)


# ── Unified Notifications & 4G SMS (v1.2) ─────────────────────────────────────
NotificationChannelType = Literal["telegram", "line", "webhook", "mqtt", "smtp", "sms"]


class NotificationChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    channel_type: NotificationChannelType
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    events: list[str] = Field(default_factory=lambda: ["alarm", "watchdog"], max_length=12)
    min_severity: Literal["info", "warning", "critical"] = "warning"


class NotificationChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    channel_type: NotificationChannelType | None = None
    enabled: bool | None = None
    config: dict[str, Any] | None = None
    events: list[str] | None = Field(default=None, max_length=12)
    min_severity: Literal["info", "warning", "critical"] | None = None


class SmsRemoteConfigUpdate(BaseModel):
    enabled: bool = False
    whitelist: list[str] = Field(default_factory=list, max_length=20)
    pin: str = Field(default="", max_length=16)
    allow_status: bool = True
    allow_reboot: bool = True
    allow_4g_reset: bool = True
    allow_tunnel: bool = True
    poll_interval_seconds: int = Field(default=20, ge=10, le=300)


class SmsSendRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32, pattern=r"^\+?[0-9\s\-]{3,32}$")
    message: str = Field(min_length=1, max_length=500)


class SmsSimulateInboundRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32)
    message: str = Field(min_length=1, max_length=300)


# ── Service Manager & Docker (v1.2) ───────────────────────────────────────────
class ServicePinRequest(BaseModel):
    unit: str = Field(min_length=2, max_length=96, pattern=r"^[a-zA-Z0-9@_.-]+$")
